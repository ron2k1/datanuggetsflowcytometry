"""How a cells table writes its numbers, in its JSON pages and its CSV alike: a channel's values
from a file as the shortest float32 decimal when every one of that file's values in the column
survives a float32 round trip (a $DATATYPE F file's, so CD4 53437.633 is not sent as
53437.6328125), whatever the table's other files hold, otherwise as float64 repr; a value that
is not a number as null (JSON) or an empty cell (CSV). The arcsinh
values and distances are float64 at full precision. Plus the run's Scale stage as run.json
records it, and the sort keys a page takes."""

from __future__ import annotations

import math

import numpy as np

from dnapp.core.errors import ApiError

SORTS = ("file", "event", "nugget", "cluster", "distance")


def float32_columns(x: np.ndarray) -> np.ndarray:
    """Per column, True when every value survives a float32 round trip (NaN counts as one)."""
    if x.size == 0:
        return np.ones(x.shape[1], dtype=bool)
    with np.errstate(over="ignore", invalid="ignore"):
        back = x.astype(np.float32).astype(np.float64)
    return ((back == x) | np.isnan(x)).all(axis=0)


def json_number(v: float, f32: bool) -> float | None:
    if not math.isfinite(v):
        return None
    return float(str(np.float32(v))) if f32 else float(v)


def csv_number(v: float, f32: bool) -> str:
    if math.isnan(v):
        return ""
    return str(np.float32(v)) if f32 else repr(float(v))


def json_rows(x: np.ndarray, f32: np.ndarray) -> list[list[float | None]]:
    """x's rows as JSON numbers; f32 is one flag per column, or a row of them per row (each row's
    own file's)."""
    flags = np.broadcast_to(f32, x.shape).tolist()
    return [
        [json_number(v, f) for v, f in zip(row, fl, strict=True)]
        for row, fl in zip(x.tolist(), flags, strict=True)
    ]


def full(x: np.ndarray) -> list:
    """float64 values at full precision; a value that is not finite as null."""
    return [[v if math.isfinite(v) else None for v in row] for row in x.tolist()]


def scale_of(record: dict) -> tuple[np.ndarray, np.ndarray] | None:
    """The Scale stage's (mean, sd) as float64 arrays when run.json's standardize is its record
    (a dict); None when it is false, null or missing: that run clustered without it."""
    st = record.get("standardize")
    if not isinstance(st, dict):
        return None
    return np.asarray(st["mean"], dtype=float), np.asarray(st["sd"], dtype=float)


def sort_key(sort: str, m: int, p: int) -> tuple[str, int | None]:
    """(kind, column) for a sort the page asked for; 422 naming sort otherwise."""
    kind, _, j = sort.partition(":")
    if not j and kind in SORTS:
        return kind, None
    if kind in ("fcs", "arcsinh") and j.isdigit() and int(j) < (m if kind == "fcs" else p):
        return kind, int(j)
    arcs = f" or arcsinh:<j> (0 to {p - 1})" if p else ""
    raise ApiError(
        "invalid_setting",
        f"sort is {sort}; it takes file, event, nugget, cluster, distance, fcs:<j> (0 to {m - 1})"
        f"{arcs}.",
        "sort",
    )


def order_rows(primary: np.ndarray, file: np.ndarray, event0: np.ndarray, desc: bool) -> np.ndarray:
    """The rows' order: by primary (descending with desc), NaN last in both orders, ties by file
    number then event0, always ascending. Stable."""
    key = np.asarray(primary, dtype=float)
    nan = np.isnan(key)
    key = np.where(nan, 0.0, key)
    if desc:
        key = -key
    return np.lexsort((event0, file, key, nan))
