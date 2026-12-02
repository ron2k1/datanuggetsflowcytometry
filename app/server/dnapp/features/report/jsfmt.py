"""The page's number formats in Python, so a report prints the strings the box plots tab prints:
shared/format.js (fmtInt, fmtNum, fmtPct, plural), cluster-panel/numbers.js (fmt3, boxLabel,
span, the table rows) and the cofactor and clustering words of shared/cofactor.js and
shared/clustering.js. toPrecision and toFixed round the exact binary value half up, Intl (V8's
ICU) rounds the shortest decimal that reads back as the value half up, so 1.0005 is '1.001' there
and '1.000' in toFixed, Math.round rounds ties toward +infinity, and String(number) writes
exponents its own way, so each is ported by what JavaScript does rather than with Python's
half-even format(). The parity test runs the JavaScript in Node on the same values
(app/tests/test_report_parity_web.py)."""

from __future__ import annotations

import math
from decimal import Decimal
from fractions import Fraction

from dnapp.core.config import CENTER_WORDS, FLOW_LEGACY, METHOD_WORDS

NONE = "–"  # numbers.js and format.js print a missing number as an en dash
HALF = Fraction(1, 2)


def _number(v) -> bool:
    """typeof v === 'number' for a JSON value: a float or an int, never a bool."""
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _neg(v: float) -> bool:
    """v < 0 or v is -0, the values Intl prints with a minus sign."""
    return v < 0 or (v == 0 and math.copysign(1.0, v) < 0)


def _group(digits: str) -> str:
    """Integer digits with en-US thousands separators."""
    head = len(digits) % 3 or 3
    parts = [digits[:head]] + [digits[i : i + 3] for i in range(head, len(digits), 3)]
    return ",".join(parts)


def js_round(v: float) -> float:
    """Math.round: the nearest integer, a tie toward +infinity; -0 for v from -0.5 to -0."""
    if not math.isfinite(v):
        return v
    f = math.floor(v)
    r = f + 1 if Fraction(v) - f >= HALF else f
    return -0.0 if r == 0 and _neg(v) else float(r)


def js_str(v: float) -> str:
    """String(v), ECMAScript's Number::toString: the shortest digits that read back as v (which
    repr finds too), laid out by the spec's rules: '1e-7', '0.00001234', '1e+21', '0' for -0."""
    if math.isnan(v):
        return "NaN"
    if v == 0:
        return "0"
    if v < 0:
        return "-" + js_str(-v)
    if math.isinf(v):
        return "Infinity"
    _, digits, exp = Decimal(repr(v)).as_tuple()
    s = "".join(map(str, digits)).rstrip("0")
    exp += len(digits) - len(s)
    k = len(s)
    n = exp + k  # v = s x 10^(n - k)
    if k <= n <= 21:
        return s + "0" * (n - k)
    if 0 < n <= 21:
        return s[:n] + "." + s[n:]
    if -6 < n <= 0:
        return "0." + "0" * (-n) + s
    e = n - 1
    mark = "+" if e >= 0 else "-"
    lead = s if k == 1 else s[0] + "." + s[1:]
    return f"{lead}e{mark}{abs(e)}"


def to_precision(v: float, p: int) -> float:
    """Number(v.toPrecision(p)): v's exact value to p significant digits, a tie away from zero,
    read back as the nearest double."""
    if not math.isfinite(v) or v == 0:
        return v if not math.isnan(v) else math.nan
    x = Fraction(abs(v))
    e = Decimal(abs(v)).adjusted()  # exact: a float's Decimal is its exact value
    n = math.floor(x / Fraction(10) ** (e - p + 1) + HALF)
    if n >= 10**p:
        n, e = n // 10, e + 1
    out = float(f"{n}e{e - p + 1}")
    return -out if v < 0 else out


def to_fixed(v: float, d: int) -> str:
    """v.toFixed(d): the exact value to d decimals, a tie away from zero; '-0.0' for a small
    negative value, '0.0' for -0."""
    if math.isnan(v):
        return "NaN"
    if abs(v) >= 1e21:
        return js_str(v)
    mark = "-" if v < 0 else ""
    n = math.floor(Fraction(abs(v)) * 10**d + HALF)
    m = str(n)
    if d:
        m = m.rjust(d + 1, "0")
        m = m[:-d] + "." + m[-d:]
    return mark + m


# ---- shared/format.js -----------------------------------------------------------------------


def fmt_int(v) -> str:
    """fmtInt: Intl.NumberFormat('en-US'): grouped, up to 3 decimals with trailing zeros
    dropped, '-0' for -0 and for a negative value that rounds to 0. ICU rounds the shortest
    decimal that reads back as v (repr's digits), half away from zero, not v's exact value."""
    if v is None:
        return NONE
    v = float(v)
    if math.isnan(v):
        return "NaN"
    if math.isinf(v):
        return "-∞" if v < 0 else "∞"
    mark = "-" if _neg(v) else ""
    thousandths = math.floor(Fraction(Decimal(repr(abs(v)))) * 1000 + HALF)
    whole, frac = divmod(thousandths, 1000)
    tail = f"{frac:03d}".rstrip("0")
    return mark + _group(str(whole)) + ("." + tail if tail else "")


def fmt_num(v) -> str:
    """fmtNum: whole numbers grouped, from 1e4 rounded (Math.round) and grouped, else four
    significant digits as String(Number(v.toPrecision(4)))."""
    if v is None:
        return NONE
    if not _number(v):
        return str(v)
    v = float(v)
    if math.isnan(v):
        return NONE
    if math.isfinite(v) and v == math.floor(v):
        return fmt_int(v)
    if abs(v) >= 1e4:
        return fmt_int(js_round(v))
    return js_str(to_precision(v, 4))


def fmt_pct(v, d: int = 1) -> str:
    return NONE if v is None else to_fixed(float(v), d) + "%"


def plural(n, word: str, words: str | None = None) -> str:
    return f"{fmt_int(n)} {word if n == 1 else (words or word + 's')}"


def share(a: float, b: float) -> str:
    """panel.js share: a as a percent of b to one decimal, '–' when b is 0."""
    return fmt_pct((100 * a) / b) if b else NONE


# ---- cluster-panel/numbers.js ------------------------------------------------------------


def fmt3(v: float) -> str:
    """Three significant digits; whole numbers from 100 up."""
    if abs(v) >= 100:
        return fmt_int(js_round(v))
    return js_str(to_precision(v, 3))


def box_label(s: dict) -> str:
    """Beside a box: its median, then its quartiles in brackets."""
    return f"{fmt3(s['median'])} [{fmt3(s['q1'])}, {fmt3(s['q3'])}]"


def span(a: float, b: float) -> str:
    return f"{fmt_num(a)} to {fmt_num(b)}"


def middle(s: dict | None) -> list[str]:
    return [fmt_num(s["median"]), span(s["q1"], s["q3"])] if s else [NONE, NONE]


def whiskers(s: dict | None) -> str:
    return span(s["lo"], s["hi"]) if s else NONE


def marker_row(label: str, a: dict | None, b: dict | None) -> list[str]:
    """markerRows' row for one marker: its label, A's median and quartiles, B's."""
    return [label, *middle(a), *middle(b)]


# ---- shared/cofactor.js ------------------------------------------------------------------


def _whole(v) -> str:
    return fmt_num(js_round(float(v)) if _number(v) else v)


def fmt_cofactor(c, how) -> str:
    return _whole(c) if how == "auto" else fmt_num(c)


def per_channel(t: dict | None) -> bool:
    return bool(t) and isinstance(t.get("cofactors"), list)


def cofactor_tag(t: dict, js: list[int] | None = None) -> str:
    if not per_channel(t):
        return f"arcsinh(x / {fmt_cofactor(t.get('cofactor'), t.get('cofactor_from'))})"
    idx = js if js is not None else range(len(t["cofactors"]))
    cs = [t["cofactors"][j] for j in idx if _number(t["cofactors"][j])]
    if not cs:
        return "arcsinh(x / c), c per channel"
    lo, hi = _whole(min(cs)), _whole(max(cs))
    return f"arcsinh(x / {lo})" if lo == hi else f"arcsinh(x / c), c per channel ({lo}–{hi})"


def transform_text(t: dict, js: list[int] | None = None) -> str:
    if t.get("name") != "arcsinh":
        return "raw values"
    return f"{cofactor_tag(t, js)}, cofactor {t.get('cofactor_from') or 'set'}"


def plot_units(transform: list[dict], js: list[int]) -> str:
    """plotUnits: a plot payload's values in its Transform stage's units."""
    t = next((x for x in transform or [] if x.get("name") == "arcsinh"), {"name": "none"})
    return transform_text(t, js)


def cofactor_why(t: dict) -> str:
    if t.get("cofactor_from") != "auto":
        return "set"
    if per_channel(t):
        floor = fmt_num(t["floor"])
        least = fmt_num(100 * t["min_negative_fraction"])
        return (
            f"auto (each channel: the SD of the cells below 0 where at least {least}% of the "
            f"kept cells are below 0, at least {floor}; else {floor})"
        )
    r = t.get("range")
    return f"auto ({f'channels up to {fmt_num(r)}' if _number(r) else 'no usable range in the headers'})"


def run_transform(rec: dict) -> dict | None:
    """runTransform: run.json's Transform stage as the record view reads it."""
    t = rec.get("transform")
    if isinstance(t, dict):
        if t.get("name") == "arcsinh" and not t.get("cofactor_from"):
            return {**t, "cofactor_from": "set"}
        return t
    s = rec.get("settings")
    if not s:
        return None
    c = s.get("cofactor")
    c = 6000 if c is None else c
    if not _number(c):
        return None
    return {"name": "arcsinh", "cofactor": c, "cofactor_from": "set"} if c > 0 else {"name": "none"}


def transform_row(rec: dict) -> str:
    """The record view's Transform line."""
    t = run_transform(rec) or {"name": "none"}
    if t.get("name") != "arcsinh":
        return "none (linear)"
    return f"{cofactor_tag(t)}, cofactor {cofactor_why(t)}"


def scale_row(rec: dict) -> str:
    """The record view's Scale line."""
    s = rec.get("standardize")
    if isinstance(s, dict):
        return (
            "every channel to mean 0 and SD 1, pooled over "
            f"{plural(s.get('cells'), 'cell')} of the clustered files"
        )
    return "none" + ("" if "standardize" in rec else " (this run.json predates the Scale stage)")


# ---- shared/clustering.js ----------------------------------------------------------------


def _words(table: tuple[tuple[str, str], ...], v) -> str:
    return next((w for k, w in table if k == v), v if isinstance(v, str) else str(v))


def clustering_of(settings: dict | None) -> dict:
    s = settings or {}
    if s.get("method") is None:
        cm = s.get("center_method")
        return {
            "method": FLOW_LEGACY["method"],
            "center_method": FLOW_LEGACY["center_method"] if cm is None else cm,
        }
    cm = s.get("center_method")
    return {"method": s["method"], "center_method": CENTER_WORDS[0][0] if cm is None else cm}


def _lowered(c: dict) -> str:
    if c["k_used"] == c["k"]:
        return ""
    if c["k"] > c["nuggets_clustered"]:
        return (
            f" (k = {fmt_int(c['k'])} asked, more than the "
            f"{fmt_int(c['nuggets_clustered'])} nuggets in use)"
        )
    n = c["k"] - c["k_used"]
    return (
        f" (k = {fmt_int(c['k'])} asked, {fmt_int(n)} cluster{'' if n == 1 else 's'} ended empty)"
    )


def clustering_rows(rec: dict) -> list[list]:
    """clusteringRows: the record view's [term, text, code] rows of the Cluster stage."""
    s = rec.get("settings") or {}
    c = rec.get("clustering")
    how = clustering_of(s)
    if not c:
        return [
            [
                "Clustering",
                (
                    f"{_words(METHOD_WORDS, how['method'])}, k = {fmt_int(s.get('k'))} asked "
                    "(this run.json predates the clustering record)"
                ),
                False,
            ],
            ["Nugget centers", _words(CENTER_WORDS, how["center_method"]), False],
        ]
    r = c.get("r") or {}
    dn = r.get("create.DN")
    return [
        ["Clustering", f"{_words(METHOD_WORDS, c['method'])}, k = {fmt_int(c['k_used'])}{_lowered(c)}", False],
        ["Nugget centers", _words(CENTER_WORDS, how["center_method"]), False],
        [
            "Nuggets",
            (
                f"{fmt_int(c['nuggets_clustered'])} clustered, {fmt_int(c['nuggets_dropped'])} "
                "dropped (weight 0)"
            ),
            False,
        ],
        ["Total WWCSS", fmt_num(c.get("total_wwcss")), False],
        ["create.DN in R", "none: these nuggets were drawn with NumPy's generator, not R's set.seed draws", False]
        if dn is None
        else ["create.DN in R", dn, True],
        ["Clustering in R", r.get("cluster"), True],
    ]  # fmt: skip
