"""The box plots tab's numbers in Python (app/web/features/cluster-panel/stats.js), for a side of
a comparison: one or more clusters, or every cluster but the other side's. Counts are exact sums
of nugget weights; a box comes from the side's sampled cells, each weighted by its file's kept
cells over its sampled cells, with the weighted quantile of stats.js (Hazen when the weights are
equal) and its whisker rule. Sums run in the order the JavaScript loops add, never pairwise
(np.sum), so every float is the screen's to the last bit; app/tests/test_report_parity_web.py
checks that in Node."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence

import numpy as np

from dnapp.core.config import BOX_MIN_CELLS

QS = (0.25, 0.5, 0.75)


def js_min(a: float, b: float) -> float:
    """Math.min: NaN wins, and -0 is below +0."""
    if math.isnan(a) or math.isnan(b):
        return math.nan
    if a == b == 0:
        return -0.0 if math.copysign(1.0, a) < 0 or math.copysign(1.0, b) < 0 else 0.0
    return min(b, a)


def js_max(a: float, b: float) -> float:
    """Math.max: NaN wins, and +0 is above -0."""
    if math.isnan(a) or math.isnan(b):
        return math.nan
    if a == b == 0:
        return 0.0 if math.copysign(1.0, a) > 0 or math.copysign(1.0, b) > 0 else -0.0
    return max(b, a)


def quantiles(x: np.ndarray, w: np.ndarray, qs: Sequence[float] = QS) -> list[float]:
    """stats.js quantile for each q of qs, x sorted ascending with weights w: value i sits at
    (C_i - w_i / 2) / W, and q interpolates between the two values around it. np.cumsum adds
    in order, as the JavaScript loop does, and the positions never fall, so the first position
    at or past q is searchsorted's left index."""
    c = np.cumsum(w)
    total = c[-1]
    before = np.concatenate(([0.0], c[:-1]))
    p = (before + w / 2) / total
    out = []
    for q in qs:
        i = int(np.searchsorted(p, q, side="left"))
        if i >= len(x):
            out.append(float(x[-1]))
        elif i == 0:
            out.append(float(x[0]))
        else:
            x0, x1, p0, p1 = float(x[i - 1]), float(x[i]), float(p[i - 1]), float(p[i])
            out.append(x0 + ((x1 - x0) * (q - p0)) / (p1 - p0))
    return out


def box_stats(xs: np.ndarray, ws: np.ndarray) -> dict | None:
    """stats.js boxStats: weighted quartiles and Tukey whiskers, None below BOX_MIN_CELLS. The
    sort is stable, as JavaScript's sort by xs[a] - xs[b] is."""
    n = len(xs)
    if n < BOX_MIN_CELLS:
        return None
    order = np.argsort(xs, kind="stable")
    x, w = xs[order], ws[order]
    q1, median, q3 = quantiles(x, w)
    iqr = q3 - q1
    lf, uf = q1 - 1.5 * iqr, q3 + 1.5 * iqr
    i = int(np.searchsorted(x, lf, side="left"))  # the first value at or above the lower fence
    j = int(np.searchsorted(x, uf, side="right")) - 1  # the last at or below the upper one
    lo = js_min(float(x[i]), q1) if i < n else math.nan
    hi = js_max(float(x[j]), q3) if j >= 0 else math.nan
    return {"n": n, "q1": q1, "median": median, "q3": q3, "lo": lo, "hi": hi}


def level(a: dict | None, b: dict | None) -> str | None:
    """stats.js level: 'high' when A's median is above B's upper quartile, 'low' below its lower
    one, else 'mid'; None without both boxes."""
    if not a or not b:
        return None
    return "high" if a["median"] > b["q3"] else "low" if a["median"] < b["q1"] else "mid"


def cell_weights(nuggets: dict, cells: dict) -> np.ndarray:
    """stats.js cellWeights: what each sampled cell stands for, its file's kept cells (the sum of
    the file's nugget weights, in nugget order) over the file's sampled cells."""
    n = cells["n"]
    if not cells.get("file") or not nuggets.get("file"):
        return np.ones(n)
    kept: dict[int, float] = {}
    for f, w in zip(nuggets["file"], nuggets["weight"]):
        kept[f] = kept.get(f, 0) + w
    sampled: dict[int, int] = {}
    for f in cells["file"]:
        sampled[f] = sampled.get(f, 0) + 1
    out = np.empty(n)
    for i, f in enumerate(cells["file"]):
        out[i] = (kept.get(f) or sampled[f]) / sampled[f]
    return out


def column(values: list[list], j: int) -> np.ndarray:
    """Column j of the cells payload's values as tab.js reads it, Float64Array.from: a missing
    value (null) is 0, not NaN."""
    return np.array([0.0 if r[j] is None else float(r[j]) for r in values], dtype=float)


def side_counts(nuggets: dict, inside: Callable[[int], bool], files: list[int]) -> dict:
    """A side's cells (the sum of its nuggets' weights, added in nugget order), the run's, its
    nuggets, and per file its cells and the file's kept cells. The web (sides.js sideCounts)
    adds shared/cells.js cellTotals per cluster instead; each weight is a whole number of kept
    cells, so both sums are exact and equal."""
    cells = total = 0.0
    count = 0
    per: dict[int, float] = {}
    kept: dict[int, float] = {}
    for f, c, w in zip(nuggets["file"], nuggets["cluster"], nuggets["weight"]):
        total += w
        kept[f] = kept.get(f, 0) + w
        if not inside(c):
            continue
        cells += w
        count += 1
        per[f] = per.get(f, 0) + w
    return {
        "cells": cells,
        "total": total,
        "nuggets": count,
        "files": {n: (per.get(n, 0), kept.get(n, 0)) for n in files},
    }


def side_rows(cells: dict, inside: Callable[[int], bool]) -> np.ndarray:
    """The indices of the sampled cells whose cluster is on the side, in the payload's order."""
    return np.array([i for i, c in enumerate(cells["cluster"]) if inside(c)], dtype=int)
