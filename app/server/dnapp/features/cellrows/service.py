"""CellRows (docs/app/cell-rows.md): a cells table's rows. The scope's cells are the rows of the
run's events_N.csv; their values are read again from each upload's FCS file through the package's
kept_values (the reader and checks a run uses) once the file is known to be the one the run read
(state.check_identity, by its sources.json or, for an older run, its gate's gates.json); only the
scope's cells are read, and their clustered channels go through the run's own arcsinh, value by
value as the run's pass does it, so each value is the one cells.csv holds on the platform that
made the run; and each cell's distance to its nugget's center is measured where it was assigned,
on the Scale stage when the run had one. A filled table is kept (an LRU bounded in bytes) and
sorted and paged from memory, its events_N.csv rows with it; one FCS read for a table runs at a
time, server-wide, and a second request for a table being filled waits for it, then finds it."""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from dnapp.core import run_sources
from dnapp.core.config import (
    CELLROWS_CACHE_BYTES,
    CELLROWS_CENTER_TOL,
    CELLROWS_READS_AT_ONCE,
    CELLROWS_WAIT_S,
    MB,
    SOURCES_FILE,
    Settings,
)
from dnapp.core.errors import ApiError
from dnapp.core.package import flow, livecells
from dnapp.core.payload import read_csv, read_json
from dnapp.core.run_outputs import clusters, kept_files
from dnapp.core.state import State
from dnapp.core.workspace import Workspace
from dnapp.features.cellrows.values import float32_columns, scale_of, timestep_values

KIND = "cellrows"
INDEX_BYTES = 6 * 8  # a row's file, event0, nugget0, cluster, distance and center
BUSY = "The server is reading other .fcs files for a cells table; try again in a moment."
SPACES = {
    (True, True): "arcsinh(x / c) of the clustered channels, each scaled to SD 1 over the run's "
    "kept cells; Euclidean, in those SD units.",
    (False, True): "arcsinh(x / c) of the clustered channels; Euclidean, in arcsinh units.",
    (True, False): "the clustered channels as the run read them, each scaled to SD 1 over the "
    "run's kept cells; Euclidean, in those SD units.",
    (False, False): "the clustered channels as the run read them; Euclidean, in the file's units.",
}
UNITS = {(True, True): "SD units", (False, True): "arcsinh units", (True, False): "SD units",
         (False, False): "file units"}  # fmt: skip
CENTERS = {
    "original": " The center is one of the nugget's cells, the one each cell was assigned by "
    "(center method original), tagged center.",
    "random": " The center is one of the nugget's cells, picked at random once the cells were "
    "assigned to a first-pass center this run did not keep (center method random), tagged center.",
    "mean": " The center is the mean of the nugget's cells (center method mean), so no cell is "
    "tagged; the cells were assigned to a first-pass center this run did not keep.",
}
TAGS = ("original", "random")  # center methods whose center is one of the nugget's cells


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class Scope:
    """A cluster's cells (cluster), or one nugget's (file, nugget0)."""

    cluster: int | None = None
    file: int | None = None
    nugget0: int | None = None

    @property
    def nugget(self) -> bool:
        return self.nugget0 is not None


@dataclass
class Run:
    rid: str
    out: Path
    created: str
    channels: list[str]  # the clustered $PnN, in run.json's order
    labels: list[str]
    cof: np.ndarray | None  # the Transform stage's cofactors; None for transform none
    scale: tuple[np.ndarray, np.ndarray] | None
    method: str
    kept: dict[int, str]  # file number -> name, the files the run clustered
    k: int
    sources: dict = field(default_factory=dict)


@dataclass
class Filled:
    """A table read and transformed: one row per cell, in file then event0 order."""

    total: int
    counts: dict[int, int]  # the scope's cells by file number
    files: dict[int, dict]  # each file read: its meta and check
    columns: list[dict]
    f32: dict[int, np.ndarray]  # each file read: its channels written as float32 (values.py)
    file: np.ndarray
    event0: np.ndarray
    nugget0: np.ndarray
    cluster: np.ndarray
    distance: np.ndarray
    center: np.ndarray | None  # cells sitting at their nugget's center (0: not the center)
    fcs: np.ndarray
    arcsinh: np.ndarray
    stats: dict[str, tuple[int, int]]  # each file read: (st_size, st_mtime_ns)

    @property
    def nbytes(self) -> int:
        return int(self.fcs.nbytes + self.arcsinh.nbytes + INDEX_BYTES * len(self.event0))

    def flags(self, rows: np.ndarray) -> np.ndarray:
        """Each of rows' float32 flags, its own file's: one row of them per row, a column each."""
        m = self.fcs.shape[1]
        flags = [self.f32[n] for n in self.file[rows].tolist()]
        return np.array(flags, dtype=bool).reshape(len(flags), m)


def scope_text(scope: Scope, name: str | None = None, cap: bool = False) -> str:
    t = f"cluster {scope.cluster}" if not scope.nugget else f"nugget {scope.nugget0 + 1} of {name}"
    return t[0].upper() + t[1:] if cap else t


def _stat(path: Path) -> tuple[int, int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return st.st_size, st.st_mtime_ns


class CellRows:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.reads = threading.BoundedSemaphore(CELLROWS_READS_AT_ONCE)
        self.lock = threading.Lock()
        self.cache: OrderedDict[tuple, Filled] = OrderedDict()
        self.checks: dict[str, tuple] = {}  # path -> (size, mtime_ns, sha256, result, at)

    # ---- RunUser ------------------------------------------------------------------------

    def run_in_use(self, ws: Workspace, rid: str) -> str | None:
        return None

    def run_deleted(self, ws: Workspace, rid: str) -> None:
        with self.lock:
            for key in [k for k in self.cache if k[0] == ws.id and k[1] == rid]:
                del self.cache[key]

    # ---- the run and the scope ------------------------------------------------------------

    def run(self, s: State, ws: Workspace, rid: str) -> Run:
        rec = s.runs.done(ws, rid)
        if rec["kind"] != "flow":
            raise ApiError(
                "wrong_state", f"Run {rid} is not a flow run; its cells cannot be listed."
            )
        out = s.runs.folder(ws, rid)
        record = read_json(out / "run.json")  # unscrubbed: the server's own use
        t = flow.run_transform(record)
        cof = None
        if t.get("name") == "arcsinh":
            cof = np.asarray(t["cofactors"] if "cofactors" in t else t["cofactor"], dtype=float)
            cof = cof if np.any(cof) else None
        kept = {n: name for n, name in kept_files(out) if (out / f"events_{n}.csv").is_file()}
        return Run(
            rid=rid,
            out=out,
            created=str(rec["created"]),
            channels=[str(c) for c in record["channels"]],
            labels=[str(c) for c in record["labels"]],
            cof=cof,
            scale=scale_of(record),
            method=flow.center_method(record.get("settings") or {}),
            kept=kept,
            k=len(clusters(out)),
            sources={"gate": rec.get("source")},
        )

    def check_scope(self, run: Run, scope: Scope) -> int | None:
        """404 for a file, nugget or cluster the run lacks; a nugget's cluster."""
        rid = run.rid
        if scope.nugget:
            if scope.file not in run.kept:
                raise ApiError(
                    "not_found", f"Run {rid} has no file {scope.file} among the files it clustered."
                )
            nug = _nuggets(run, scope.file)
            n = len(nug)
            if scope.nugget0 >= n:
                raise ApiError(
                    "not_found",
                    f"File {scope.file} of run {rid} has {n} nuggets, numbered 0 to {n - 1} in "
                    f"nuggets_{scope.file}.csv; there is no nugget0 {scope.nugget0}.",
                )
            return int(nug["cluster"].iloc[scope.nugget0])
        if not 1 <= scope.cluster <= run.k:
            raise ApiError(
                "not_found",
                f"Run {rid} has clusters 1 to {run.k}; there is no cluster {scope.cluster}.",
            )
        return scope.cluster

    def scope_rows(self, run: Run, scope: Scope) -> dict[int, tuple[np.ndarray, ...]]:
        """(event0, nugget0, cluster) of the scope's cells in each file that holds any, by file
        number, from events_N.csv, event0 ascending."""
        files = [scope.file] if scope.nugget else sorted(run.kept)
        out = {}
        for n in files:
            ev = _events(run, n)
            keep = ev[1] == scope.nugget0 if scope.nugget else ev[2] == scope.cluster
            if keep.any():
                out[n] = tuple(a[keep] for a in ev)
        return out

    # ---- sources --------------------------------------------------------------------------

    def sources(self, s: State, ws: Workspace, run: Run) -> dict:
        """sources.json, or for a run made before runs wrote it, the same record from its gate
        while it stands and agrees with the uploads; 409 otherwise. Either way, each kept file
        must be the record's file of that number and name."""
        rid = run.rid
        got = run_sources.read(run.out, rid)
        if got is None:
            got = self._from_gate(s, ws, run)
        by = {int(f["number"]): f for f in got["files"]}
        for n, name in run.kept.items():
            if n not in by or by[n]["name"] != name:
                raise ApiError(
                    "wrong_state",
                    f"Run {rid}'s file {n}, {name}, is not in its record of files ({_against(got)}), so its cells can't be traced to the uploads.",
                )
        return got

    def _from_gate(self, s: State, ws: Workspace, run: Run) -> dict:
        rid, gid = run.rid, run.sources.get("gate")
        pre = f"Run {rid} was made before runs kept a record of their files ({SOURCES_FILE}), and its gate {gid}"
        gate = s.gates.find(ws, gid) if gid else None
        if gate is None:
            raise ApiError(
                "wrong_state",
                f"{pre} has been deleted, so its cells can't be traced to the uploads.",
            )
        unreadable = ApiError("wrong_state", f"{pre} has no readable record of them.")
        if s.gates.status(ws, gate) != "done":
            raise unreadable
        try:
            entries = flow.gate_entries(s.gates.folder(ws, gid))
        except (OSError, ValueError):
            raise unreadable from None
        uploads = [str(u) for u in gate["uploads"]]

        def untraced(what: str) -> ApiError:
            return ApiError(
                "wrong_state",
                f"{pre} records {what}, so its cells can't be traced to the uploads.",
            )

        if len(entries) != len(uploads):
            raise untraced(f"{_count(len(entries), 'file')} for {_count(len(uploads), 'upload')}")
        for e, uid in zip(entries, uploads, strict=True):
            up = s.uploads.find(ws, uid)
            if up is None:
                continue  # the read names it: no longer in this workspace
            same = up["name"] == e["name"] and int(up["bytes"]) == int(e["size"])
            if not same or (up.get("sha256") and up["sha256"] != e["sha256"]):
                raise untraced(
                    f"file {e['number']} as {e['name']} ({int(e['size']):,} bytes), which isn't "
                    f"upload {uid} ({up['name']}, {int(up['bytes']):,} bytes)"
                )
        return run_sources.from_gate(gid, entries, uploads)

    # ---- one file, checked and read ------------------------------------------------------------

    def path_of(self, s: State, ws: Workspace, run: Run, src: dict) -> Path:
        who = _who(src, run)
        up = s.uploads.find(ws, src["upload"])
        if up is None:
            raise ApiError(
                "wrong_state",
                f"{who}, is no longer in this workspace, so its cells can't be read back. Upload it again and make the run again.",
            )
        path = s.uploads.path(ws, up)
        if not path.is_file():
            raise ApiError("wrong_state", f"{who}, is missing from the workspace's uploads.")
        return path

    def check(self, path: Path, src: dict, run: Run, record: dict) -> dict:
        """The file's identity against the run's record, re-hashed only when the file changed on
        disk since it was last checked; 409 naming the file unless it matches."""
        st = _stat(path)
        key = str(path)
        with self.lock:
            hit = self.checks.get(key)
        if hit and st and hit[:3] == (*st, src["sha256"]) and hit[3] == "match":
            result, at = hit[3], hit[4]
        else:
            result, at = flow.file_check(path, int(src["size"]), str(src["sha256"])), now()
            if st:
                with self.lock:
                    self.checks[key] = (*st, src["sha256"], result, at)
        if result == "missing":
            raise ApiError(
                "wrong_state", f"{_who(src, run)}, is missing from the workspace's uploads."
            )
        if result != "match":
            what = "size" if result == "size" else "SHA-256"
            raise ApiError(
                "wrong_state",
                f"{_who(src, run)}, isn't the file the run read: its {what} differs from the run's record ({_against(record)}).",
            )
        return {"sha256": "match", "against": record["from"], "at": at}

    def preflight(
        self, s: State, ws: Workspace, run: Run, src: dict, record: dict, cells: int | None
    ) -> tuple:
        """(path, check) for one file of a table, before any of its events is read: the upload
        is here and is the file the run read, its $PnN names are each one channel, and reading
        its cells (the scope's in it; None for a kept table, which reads nothing) fits in the
        memory free now. Each refusal names the file by its upload."""
        path = self.path_of(s, ws, run, src)
        check = self.check(path, src, run, record)
        pnn = [str(c) for c in src["pnn"]]
        dup = next((c for c in pnn if pnn.count(c) > 1), None)
        if dup is not None:
            raise ApiError(
                "wrong_state",
                f"{_who(src, run)}: its channel {dup} appears more than once among the file's "
                "$PnN names, so its values can't be read back by name.",
            )
        if cells is not None:
            self.admit(src, run, cells)
        return path, check

    def admit(self, src: dict, run: Run, rows: int) -> None:
        """503 when reading rows of the file would not fit in the read's part of the memory free
        now, by the package's own estimate of a run's read: the share the package gives a run,
        divided between the flow jobs the server runs at once and the table read, so the read
        never plans on more than a flow job's part (flow.cluster_stage)."""
        readers = self.settings.workers + CELLROWS_READS_AT_ONCE
        need, budget = flow.read_memory(int(src["n_events"]), len(src["pnn"]), rows, readers)
        if budget is not None and need > budget:
            raise ApiError(
                "busy",
                f"Reading {src['name']} (upload {src['upload']}) for its cells needs about "
                f"{need / MB:,.0f} MB of memory, and the server has {budget / MB:,.0f} MB to "
                "spare now; try again in a moment.",
            )

    def read_file(
        self, run: Run, src: dict, path: Path, columns: list[str], scope_rows: tuple
    ) -> dict:
        """One file's scope cells, and only those (scope_rows: their event0, ascending, nugget0
        and cluster): their values on columns, their arcsinh, their distance to their nugget's
        center and the center tag, with the file's meta. arcsinh(x / c) is taken value by value
        on a contiguous float64 array, as the run's pass over its kept cells takes it, so a cell's
        values don't depend on the other cells read with it."""
        who = _who(src, run)
        pnn = [str(c) for c in src["pnn"]]
        n = int(src["number"])
        event0, nugget0, _ = scope_rows
        self.admit(src, run, len(event0))
        try:
            values, spill = livecells.rows_values(
                path, int(src["n_events"]), pnn, src["pns"], event0, columns
            )
        except ApiError as e:
            raise ApiError("wrong_state", f"{who}: {e.message}") from None
        x = np.ascontiguousarray(values[:, [columns.index(c) for c in run.channels]])
        arcs = np.ascontiguousarray(np.arcsinh(x / run.cof)) if run.cof is not None else x
        distance, center = _distances(run, n, arcs, nugget0)
        try:
            head = flow.fcs_header(path)
        except Exception:  # noqa: BLE001  the values were read; the header's notes are extras
            head = {"fil": None, "spillover": False, "notes": [None] * len(pnn)}
        # Time as its stored value x $TIMESTEP in decimal (values.timestep_values), set after x was
        # copied out, so the arcsinh and the distance keep flowio's float64 product as the run did
        t = head.get("time")
        if t is not None and t < len(pnn) and pnn[t] in columns:
            j = columns.index(pnn[t])
            values[:, j] = timestep_values(values[:, j], head["timestep"], head["datatype"])
        return {
            "fcs": values,
            "arcsinh": arcs if run.cof is not None else np.empty((len(event0), 0)),
            "distance": distance,
            "center": center,
            "spill": spill,
            "head": head,
        }

    # ---- the table ------------------------------------------------------------------------------

    def cached(self, key: tuple) -> Filled | None:
        """The filled table for key while every file it read is unchanged on disk."""
        with self.lock:
            got = self.cache.get(key)
        if got is None:
            return None
        if any(_stat(Path(p)) != st for p, st in got.stats.items()):
            with self.lock:
                self.cache.pop(key, None)
            return None
        with self.lock:
            if key in self.cache:
                self.cache.move_to_end(key)
        return got

    def keep(self, key: tuple, filled: Filled) -> None:
        if filled.nbytes > CELLROWS_CACHE_BYTES:
            return  # served, not kept
        with self.lock:
            self.cache[key] = filled
            self.cache.move_to_end(key)
            while sum(f.nbytes for f in self.cache.values()) > CELLROWS_CACHE_BYTES:
                self.cache.popitem(last=False)

    def lookup(self, ws: Workspace, run: Run, scope: Scope, only: int | None) -> Filled | None:
        """The table the server keeps for scope (only file only's, when given), else the whole
        scope's, which holds it; None when it keeps neither. A table found so takes its rows from
        memory, so its events_N.csv isn't read again."""
        key = (ws.id, run.rid, run.created, scope)
        for k in ((*key, only), (*key, None)):
            got = self.cached(k)
            if got is not None:
                return got
        return None

    def acquire(self) -> None:
        if not self.reads.acquire(timeout=CELLROWS_WAIT_S):
            raise ApiError("busy", BUSY)

    def fill(
        self,
        s: State,
        ws: Workspace,
        run: Run,
        scope: Scope,
        only: int | None,
        rows: dict[int, tuple],
        record: dict,
        take: Callable[[], None],
    ) -> Filled:
        """The table of scope's cells (only file only's, when given), from the cache or read: a
        fill takes the server's one read, then looks in the cache again, so a second request
        for a table being filled waits for it and reads nothing."""
        got = self.lookup(ws, run, scope, only)
        if got is not None:
            return got
        take()
        self.acquire()
        try:
            got = self.lookup(ws, run, scope, only)
            if got is not None:
                return got
            filled = self._read(s, ws, run, scope, only, rows, record)
            # kept before the read is let go, so a request waiting finds it
            self.keep((ws.id, run.rid, run.created, scope, only), filled)
        finally:
            self.reads.release()
        return filled

    def _read(self, s, ws, run: Run, scope: Scope, only, rows, record) -> Filled:
        by = {int(f["number"]): f for f in record["files"]}
        numbers = [n for n in sorted(rows) if only is None or n == only]
        first = first_file(run, scope, by, sorted(rows))
        columns = first["pnn"]
        parts, files, stats = [], {}, {}
        checked = {n: self.preflight(s, ws, run, by[n], record, len(rows[n][0])) for n in numbers}
        for n in numbers:
            src = by[n]
            path, check = checked[n]
            st = _stat(path)
            got = self.read_file(run, src, path, columns, rows[n])
            if st:
                stats[str(path)] = st
            files[n] = _meta(src, len(rows[n][0]), check, got)
            parts.append((n, rows[n], got))
        return _filled(run, rows, parts, files, stats, columns, first)


# ---- helpers ------------------------------------------------------------------------------------


def _count(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def _who(src: dict, run: Run) -> str:
    return f"{src['name']} (upload {src['upload']}), file {src['number']} of run {run.rid}"


def _against(record: dict) -> str:
    return SOURCES_FILE if record.get("from") == SOURCES_FILE else "the gate's gates.json"


def _events(run: Run, n: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    import pandas as pd

    ev = pd.read_csv(run.out / f"events_{n}.csv", usecols=["event0", "nugget0", "cluster"])
    return (ev["event0"].to_numpy(np.int64), ev["nugget0"].to_numpy(np.int64),
            ev["cluster"].to_numpy(np.int64))  # fmt: skip


def _nuggets(run: Run, n: int):
    return read_csv(run.out / f"nuggets_{n}.csv")


def _distances(run: Run, n: int, arcs: np.ndarray, nugget0: np.ndarray):
    """Each cell's distance to its nugget's center where it was assigned (the Scale stage's
    space when the run had one), and per cell how many of its nugget's cells sit at the center
    (0 for a cell that does not; None for a center method whose center is no cell)."""
    centers = _nuggets(run, n)[run.labels].to_numpy(dtype=float)
    if run.scale is not None:
        mean, sd = run.scale
        xs, cs = (arcs - mean) / sd, (centers - mean) / sd
    else:
        xs, cs = arcs, centers
    c = cs[nugget0]
    distance = np.sqrt(((xs - c) ** 2).sum(axis=1))
    if run.method not in TAGS:
        return distance, None
    at = distance <= CELLROWS_CENTER_TOL * (1.0 + np.sqrt((c**2).sum(axis=1)))
    tied = np.bincount(nugget0[at], minlength=len(cs))
    distance = np.where(at, 0.0, distance)
    return distance, np.where(at, tied[nugget0], 0)


def _meta(src: dict, cells: int, check: dict, got: dict) -> dict:
    name = src["name"]
    comp = (f"{name} has a compensation matrix; the app applies no compensation of its own, so its "
            "values are the ones the file holds.") if got["spill"] or got["head"]["spillover"] else None  # fmt: skip
    return {
        "number": int(src["number"]),
        "name": name,
        "upload": src["upload"],
        "n_events": int(src["n_events"]),
        "cells": cells,
        "sha256": str(src["sha256"]),
        "fil": got["head"]["fil"],
        "check": check,
        "compensation": comp,
        "notes": got["head"]["notes"],
    }


def first_file(run: Run, scope: Scope, by: dict[int, dict], numbers: list[int]) -> dict:
    """The channels a table shows: those of its first file (by number) that each of its files
    has, in that file's order, as {pnn, pns, keep} where keep is each one's index among the
    first file's channels. The files of a run share the channels it clustered, so those are
    always among them. A scope with no cells takes its nugget's file, or the run's first."""
    numbers = numbers or [scope.file or min(run.kept)]
    f = by[numbers[0]]
    pnn, pns = [str(c) for c in f["pnn"]], [str(c) for c in f["pns"]]
    every = [{str(c) for c in by[n]["pnn"]} for n in numbers[1:]]
    keep = [j for j, c in enumerate(pnn) if all(c in e for e in every)]
    return {"pnn": [pnn[j] for j in keep], "pns": [pns[j] for j in keep], "keep": keep}


def columns_of(run: Run, first: dict, notes: list | None = None) -> list[dict]:
    """Each channel first (first_file) names, in its order: $PnN, $PnS, the label (the run's
    for a clustered channel, else "$PnS ($PnN)" or the $PnN), its index among the arcsinh
    columns (None when not clustered, or under transform none), and what flowio's preprocess
    did to its values (None for nothing, or when no file was read)."""
    pnn, pns = [str(c) for c in first["pnn"]], [str(c) for c in first["pns"]]
    out = []
    for j, c in enumerate(pnn):
        k = run.channels.index(c) if c in run.channels else None
        label = run.labels[k] if k is not None else (f"{pns[j]} ({c})" if pns[j] else c)
        note = notes[j] if notes and j < len(notes) else None
        out.append({"pnn": c, "pns": pns[j], "label": label,
                    "clustered": k if run.cof is not None else None, "note": note})  # fmt: skip
    return out


def _filled(run: Run, rows, parts, files, stats, columns, first: dict) -> Filled:
    p = len(run.channels) if run.cof is not None else 0
    m = len(columns)

    def cat(get, shape, dtype=float):
        arrays = [get(n, r, g) for n, r, g in parts]
        return np.concatenate(arrays) if arrays else np.empty(shape, dtype=dtype)

    fcs = cat(lambda n, r, g: g["fcs"], (0, m))
    tagged = run.method in TAGS
    notes = files[parts[0][0]]["notes"] if parts else None
    notes = [notes[j] if j < len(notes) else None for j in first["keep"]] if notes else None
    for f in files.values():
        f.pop("notes", None)
    return Filled(
        total=sum(len(r[0]) for r in rows.values()),
        counts={n: len(r[0]) for n, r in rows.items()},
        files=files,
        columns=columns_of(run, first, notes),
        f32={n: float32_columns(g["fcs"]) for n, _, g in parts},
        file=cat(lambda n, r, g: np.full(len(r[0]), n, dtype=np.int64), (0,), np.int64),
        event0=cat(lambda n, r, g: r[0], (0,), np.int64),
        nugget0=cat(lambda n, r, g: r[1], (0,), np.int64),
        cluster=cat(lambda n, r, g: r[2], (0,), np.int64),
        distance=cat(lambda n, r, g: g["distance"], (0,)),
        center=cat(lambda n, r, g: g["center"], (0,), np.int64) if tagged else None,
        fcs=fcs,
        arcsinh=cat(lambda n, r, g: g["arcsinh"], (0, p)),
        stats=stats,
    )
