"""A cells table's request, checked before anything is read, and its JSON page (contract section
3.9): the file filter, the sort and order, the caps (a table holds at most the server's table cap,
lowered until one table fits in the values the server keeps), and the page's body, sorted and cut
from the filled table, opened at the page that holds a cell when the page asks for it."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from dnapp.core.config import CELLROWS_CACHE_BYTES, CELLROWS_PAGE_MAX, SOURCES_FILE, Caps
from dnapp.core.errors import ApiError
from dnapp.features.cellrows.service import (
    CENTERS,
    INDEX_BYTES,
    SPACES,
    UNITS,
    Filled,
    Run,
    Scope,
    columns_of,
    first_file,
    scope_text,
)
from dnapp.features.cellrows.values import full, json_rows, order_rows, sort_key


@dataclass
class Ask:
    """What a page asks for: a file filter, the sort, a page, and a cell to open at."""

    file: int | None = None
    sort: str = "file"
    order: str = "asc"
    offset: int = 0
    limit: int = 500
    at: int | None = None
    at_file: int | None = None


def table_cap(caps: Caps, run: Run, first: dict) -> int:
    """The cells one table holds here: the server's cap, lowered until one table's values (every
    channel, the arcsinh, the index columns) fit in the bytes the server keeps filled."""
    p = len(run.channels) if run.cof is not None else 0
    row = 8 * (len(first["pnn"]) + p) + INDEX_BYTES
    return min(caps.cellrows_table_max, CELLROWS_CACHE_BYTES // row)


def file_list(counts: dict[int, int], by: dict[int, dict]) -> str:
    return ", ".join(f"{by[n]['name']} {c:,}" for n, c in sorted(counts.items()) if c)


def check_file(file: int | None, scope: Scope, counts: dict[int, int], by: dict[int, dict]) -> int:
    """The cells the file filter keeps (every file's when None); 422 naming file for a file
    that holds none of the scope's cells."""
    name = by[scope.file]["name"] if scope.nugget else None
    holding = {n: c for n, c in counts.items() if c}
    if file is not None and file not in holding:
        files = ", ".join(f"{n} ({by[n]['name']})" for n in sorted(holding)) or "none"
        raise ApiError(
            "invalid_setting",
            f"File {file} holds no cells of {scope_text(scope, name)}; the files that do are "
            f"{files}.",
            "file",
        )
    return holding.get(file, 0) if file is not None else sum(holding.values())


def check_ask(
    ask: Ask, run: Run, scope: Scope, counts: dict[int, int], by: dict[int, dict], caps: Caps
) -> tuple[int, int]:
    """(matched, cap); 422 for a filter, sort or order the table can't take, 413 for a table
    over the cap, naming the files to pick from."""
    name = by[scope.file]["name"] if scope.nugget else None
    text = scope_text(scope, name)
    holding = {n: c for n, c in counts.items() if c}
    check_file(ask.file, scope, counts, by)
    first = first_file(run, scope, by, sorted(holding))
    p = len(run.channels) if run.cof is not None else 0
    sort_key(ask.sort, len(first["pnn"]), p)
    if ask.order not in ("asc", "desc"):
        raise ApiError("invalid_setting", f"order is {ask.order}; it takes asc or desc.", "order")
    if ask.at is not None and ask.at_file is None and not scope.nugget:
        raise ApiError(
            "invalid_setting",
            "at_file: a cluster's table opens at a cell by its file and event0.",
            "at_file",
        )
    matched = holding.get(ask.file, 0) if ask.file is not None else sum(holding.values())
    cap = table_cap(caps, run, first)
    if matched > cap:
        one = ask.file if ask.file is not None else (scope.file if scope.nugget else None)
        if one is None:
            raise ApiError(
                "too_large",
                f"{scope_text(scope, name, cap=True)} has {matched:,} cells, more than the {cap:,} one table shows on this server. Pick one file: {file_list(holding, by)}.",
                "file",
            )
        exp = caps.cellrows_export_max
        who = (
            f"{scope_text(scope, name, cap=True)} has"
            if scope.nugget
            else f"{by[one]['name']} holds"
        )
        head = f"{who} {matched:,} cells{'' if scope.nugget else f' of {text}'}, more than the {cap:,} one table shows on this server"
        if exp is None or matched <= exp:
            raise ApiError("too_large", f"{head}; Download CSV gives them all.", "file")
        raise ApiError(
            "too_large",
            f"{head}, and more than the {exp:,} it exports at once: the run's events_{one}.csv lists them, and the app run on your own computer (local mode) shows them all.",
            "file",
        )
    return matched, cap


def body(
    run: Run,
    scope: Scope,
    cluster: int,
    ask: Ask,
    filled: Filled | None,
    counts: dict[int, int],
    by: dict[int, dict],
    record: dict,
    caps: Caps,
    cap: int,
) -> dict:
    holding = {n: c for n, c in counts.items() if c}
    first = first_file(run, scope, by, sorted(holding))
    total, matched = sum(holding.values()), 0
    rows: dict = {"file": [], "event0": [], "nugget0": [], "cluster": [], "distance": [],
                  "center": None if run.method not in ("original", "random") else [], "fcs": [], "arcsinh": []}  # fmt: skip
    offset, hit = ask.offset, None
    if filled is not None:
        sel = np.arange(len(filled.event0))
        if ask.file is not None:
            sel = np.flatnonzero(filled.file == ask.file)
        matched = len(sel)
        kind, j = sort_key(ask.sort, filled.fcs.shape[1], filled.arcsinh.shape[1])
        key = {"file": filled.file, "event": filled.event0, "nugget": filled.nugget0,
               "cluster": filled.cluster, "distance": filled.distance}.get(kind)  # fmt: skip
        if key is None:
            key = (filled.fcs if kind == "fcs" else filled.arcsinh)[:, j]
        idx = sel[order_rows(key[sel], filled.file[sel], filled.event0[sel], ask.order == "desc")]
        if ask.at is not None:
            where = ask.at_file if ask.at_file is not None else scope.file
            pos = np.flatnonzero((filled.file[idx] == where) & (filled.event0[idx] == ask.at))
            if pos.size:
                offset = int(pos[0] // ask.limit * ask.limit)
                hit = int(pos[0] - offset)
        pg = idx[offset : offset + ask.limit]
        rows = {
            "file": filled.file[pg].tolist(),
            "event0": filled.event0[pg].tolist(),
            "nugget0": filled.nugget0[pg].tolist(),
            "cluster": filled.cluster[pg].tolist(),
            "distance": [r[0] for r in full(filled.distance[pg][:, None])],
            "center": filled.center[pg].tolist() if filled.center is not None else None,
            "fcs": json_rows(filled.fcs[pg], filled.flags(pg)),
            "arcsinh": full(filled.arcsinh[pg]),
        }
    files = []
    for n in sorted(holding):
        read = filled.files.get(n) if filled is not None else None
        src = by[n]
        files.append(dict(read, cells=holding[n]) if read else {
            "number": n, "name": src["name"], "upload": src["upload"], "n_events": int(src["n_events"]),
            "cells": holding[n], "sha256": str(src["sha256"]), "fil": None, "check": None, "compensation": None,
        })  # fmt: skip
    arcs = run.cof is not None
    cof = np.broadcast_to(run.cof, (len(run.channels),)) if arcs else []
    space = (run.scale is not None, arcs)
    s = {"kind": "cluster", "cluster": scope.cluster} if not scope.nugget else {
        "kind": "nugget", "file": scope.file, "nugget0": scope.nugget0, "nugget": scope.nugget0 + 1, "cluster": cluster}  # fmt: skip
    return {
        "run_id": run.rid,
        "scope": s,
        "file": ask.file,
        "total": total,
        "matched": matched
        if filled is not None
        else (holding.get(ask.file, 0) if ask.file else total),
        "offset": offset,
        "limit": ask.limit,
        "sort": ask.sort,
        "order": ask.order,
        "at": hit,
        "source": "sources.json" if record.get("from") == SOURCES_FILE else "gate",
        "files": files,
        "channels": filled.columns if filled is not None else columns_of(run, first),
        "arcsinh": [
            {"label": run.labels[k], "pnn": c, "cofactor": float(cof[k])}
            for k, c in enumerate(run.channels)
        ]
        if arcs
        else [],
        "transform": "arcsinh" if arcs else "none",
        "distance": {
            "space": {
                (True, True): "scaled",
                (False, True): "arcsinh",
                (True, False): "fcs scaled",
                (False, False): "fcs",
            }[space],
            "center": run.method,
            "unit": UNITS[space],
            "text": "Distance to the nugget's center, where each cell was assigned to its nugget: "
            + SPACES[space]
            + CENTERS.get(run.method, CENTERS["mean"]),
        },
        "limits": {
            "page_max": CELLROWS_PAGE_MAX,
            "table_max": cap,
            "export_max": caps.cellrows_export_max,
        },
        "rows": rows,
    }
