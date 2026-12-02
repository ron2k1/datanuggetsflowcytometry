"""A cells table as one CSV (docs/app/cell-rows.md, the CSV): every file of the scope is checked
before the first byte goes out, then streamed one file at a time (its read, then its rows in
chunks of CELLROWS_CSV_ROWS), so memory holds one file's read and one chunk. A filled table the
server keeps is written instead of read again. A read that fails once the stream has started
raises, which ends the response unfinished rather than with a CSV that looks whole. Formula
safety: the header and every file and upload cell go through safe_cell; numbers are the
server's own and can't start a formula."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterator

import numpy as np

from dnapp.core.config import CELLROWS_CSV_ROWS
from dnapp.core.http import safe_cell
from dnapp.features.cellrows.service import CellRows, Filled, Run, Scope, columns_of, first_file
from dnapp.features.cellrows.values import csv_number, float32_columns


def csv_name(rid: str, scope: Scope, file: int | None) -> str:
    if scope.nugget:
        return f"{rid}-file{scope.file}-nugget{scope.nugget0 + 1}-cells.csv"
    return f"{rid}-cluster{scope.cluster}{f'-file{file}' if file else ''}-cells.csv"


def header(run: Run, columns: list[dict]) -> list[str]:
    head = ["file", "file_number", "upload", "sha256", "fcs_event", "event0", "total_events",
            "nugget", "nugget0", "cluster", "distance", "center"]  # fmt: skip
    head += [f"fcs:{c['pnn']}" for c in columns]
    if run.cof is not None:
        head += [f"arcsinh:{label}" for label in run.labels]
    return [safe_cell(h) for h in head]


def _lines(rows: list[list[str]]) -> bytes:
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(rows)
    return out.getvalue().encode("utf-8")


def _chunks(src: dict, part: dict, f32: np.ndarray, tagged: bool) -> Iterator[bytes]:
    """part: one file's event0, nugget0, cluster, distance, center, fcs and arcsinh rows."""
    name, uid = safe_cell(str(src["name"])), safe_cell(str(src["upload"]))
    number, sha, total = str(src["number"]), str(src["sha256"]), str(int(src["n_events"]))
    flags = f32.tolist()
    for a in range(0, len(part["event0"]), CELLROWS_CSV_ROWS):
        b = a + CELLROWS_CSV_ROWS
        ev, nug, cl = (
            part["event0"][a:b].tolist(),
            part["nugget0"][a:b].tolist(),
            part["cluster"][a:b].tolist(),
        )
        dist = part["distance"][a:b].tolist()
        cen = part["center"][a:b].tolist() if tagged else [None] * len(ev)
        fcs, arcs = part["fcs"][a:b].tolist(), part["arcsinh"][a:b].tolist()
        rows = []
        for i, e in enumerate(ev):
            row = [name, number, uid, sha, str(e + 1), str(e), total, str(nug[i] + 1), str(nug[i]),
                   str(cl[i]), csv_number(dist[i], False), "" if cen[i] is None else ("1" if cen[i] else "0")]  # fmt: skip
            row += [csv_number(v, f) for v, f in zip(fcs[i], flags, strict=True)]
            row += [csv_number(v, False) for v in arcs[i]]
            rows.append(row)
        yield _lines(rows)


def from_filled(
    filled: Filled, file: int | None, by: dict[int, dict]
) -> Iterator[tuple[dict, dict]]:
    for n in sorted(filled.counts):
        if (file is not None and n != file) or n not in filled.files:
            continue
        sel = filled.file == n
        yield by[n], {
            "event0": filled.event0[sel], "nugget0": filled.nugget0[sel], "cluster": filled.cluster[sel],
            "distance": filled.distance[sel], "center": filled.center[sel] if filled.center is not None else None,
            "fcs": filled.fcs[sel], "arcsinh": filled.arcsinh[sel],
        }  # fmt: skip


def stream(
    svc: CellRows,
    run: Run,
    scope: Scope,
    file: int | None,
    rows: dict[int, tuple] | None,
    counts: dict[int, int],
    by: dict[int, dict],
    paths: dict[int, object],
    filled: Filled | None,
) -> Iterator[bytes]:
    """The CSV's bytes: the header, then each file's rows in event0 order, each file's values
    by its own float32 check, kept or read. counts holds the scope's cells by file, rows their
    events_N.csv rows (None for a kept table, filled, which holds them) and paths each file's
    checked path, by number."""
    numbers = [n for n in sorted(counts) if file is None or n == file]
    first = first_file(run, scope, by, sorted(counts))
    columns = filled.columns if filled is not None else columns_of(run, first)
    pnn = [c["pnn"] for c in columns]
    tagged = run.method in ("original", "random")
    yield _lines([header(run, columns)])
    if filled is not None:
        for src, part in from_filled(filled, file, by):
            yield from _chunks(src, part, filled.f32[int(src["number"])], tagged)
        return
    for n in numbers:
        src = by[n]
        svc.acquire()
        try:
            got = svc.read_file(run, src, paths[n], pnn, rows[n])
        finally:
            svc.reads.release()
        event0, nugget0, cluster = rows[n]
        part = {"event0": event0, "nugget0": nugget0, "cluster": cluster, **got}
        yield from _chunks(src, part, float32_columns(got["fcs"]), tagged)
