"""How a cells table writes its numbers, in its JSON pages and its CSV alike: a channel's values
from a file as the shortest float32 decimal when every one of that file's values in the column
survives a float32 round trip (a $DATATYPE F file's, so CD4 53437.633 is not sent as
53437.6328125), whatever the table's other files hold, otherwise as float64 repr; a value that
is not a number as null (JSON) or an empty cell (CSV). A Time channel $TIMESTEP scales, in a
$DATATYPE I or F file, comes in as its stored value times $TIMESTEP worked in decimal where that
is exact (timestep_values). The arcsinh values and distances are float64 at full precision. Plus
the run's Scale stage as run.json records it, and the sort keys a page takes."""

from __future__ import annotations

import math
from decimal import Decimal, InvalidOperation

import numpy as np

from dnapp.core.errors import ApiError

SORTS = ("file", "event", "nugget", "cluster", "distance")
EXACT_INT = 2**53  # the integers a float64 holds exactly
EXACT_TENS = 22  # 10 ** k is exact in a float64 up to k = 22
POW10 = np.array([float(10**i) for i in range(EXACT_TENS + 1)])  # exact, not the platform's pow
# a stored integer found again from flowio's product: below 2**51 two integers never give the
# same float64 product, so the one found is the file's
STORED_INT_MAX = 2**50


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


def _step(step: str) -> tuple[int, int] | None:
    """$TIMESTEP as written, as the exact fraction m / 10**k, m at most 2**53 and k at most 22, or
    None for a step that is not that or not a positive number. Worked on its digits, not in a
    decimal context, which would round a step of more than its precision's digits."""
    try:
        d = Decimal(step.strip())
    except InvalidOperation:
        return None
    if not d.is_finite() or d <= 0:
        return None
    _, digits, exp = d.as_tuple()
    digits, exp = list(digits), int(exp)
    while len(digits) > 1 and digits[-1] == 0:
        digits.pop()
        exp += 1
    if len(digits) + max(exp, 0) > 16 or -exp > EXACT_TENS:
        return None
    m = int("".join(map(str, digits))) * 10 ** max(exp, 0)
    return (m, -min(exp, 0)) if m <= EXACT_INT else None


def timestep_values(v: np.ndarray, step: str, datatype: str) -> np.ndarray:
    """A Time channel's values, which flowio's preprocess gives as stored value x float($TIMESTEP)
    in float64, each as the stored value's shortest decimal times $TIMESTEP as the header writes
    it, worked in decimal: 1036 ticks at 0.0001 is 0.1036, not 0.10360000000000001, and a float32
    file's 0.1 at 0.01 is 0.001, not 0.0010000000149011613. Only a $DATATYPE I or F file's: the
    stored value is looked for as an integer below 2**50, and in an F file also as a float32, by
    its shortest decimal a / 10**j; it is found when it times float(step) gives the value back bit
    for bit, which no other integer or float32 does. A $DATATYPE D file's value stays as it is: a
    float64 a few ulps off a whole number gives the whole number's product, so its stored value
    can't be told from the product. A value changes only when its stored value is found and the
    product a x m / 10**(j + k) is exact until its one rounding to float64 (a x m at most 2**53,
    j + k at most 22). Any other value, and every value under a step _step refuses, stays."""
    kind = datatype.strip().upper()
    frac = _step(step)
    if frac is None or kind not in ("I", "F"):
        return v
    m, k = frac
    s = float(step)
    out = np.array(v, dtype=float)
    with np.errstate(all="ignore"):
        q = out / s
        a = np.rint(q)
        j = np.zeros(out.shape, dtype=np.int64)
        finite = np.isfinite(out)
        hit = finite & (np.abs(a) <= STORED_INT_MAX) & (a * s == out)
        if kind == "F":
            x = q.astype(np.float32)
            xd = x.astype(float)
            rest = finite & ~hit & (xd * s == out)
            for p in range(1, EXACT_TENS - k + 1):
                if not rest.any():
                    break
                ap = np.rint(xd * POW10[p])
                now = rest & (np.abs(ap) <= EXACT_INT) & ((ap / POW10[p]).astype(np.float32) == x)
                a, j = np.where(now, ap, a), np.where(now, p, j)
                hit, rest = hit | now, rest & ~now
        hit &= np.abs(a) <= EXACT_INT // m
        out[hit] = (a[hit] * m) / POW10[j[hit] + k]
    return out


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
