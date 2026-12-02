"""A report's numbers and every string its PDF prints, computed once in the job's worker and
written to report.json beside the PDF; pdf.py draws only what this returns, so the numbers drawn
are the numbers tested. Counts are exact sums of nugget weights; boxes follow stats.js on the
run's sampled cells (stats.py); the strings follow the page's formats (jsfmt.py). The side words
and the head line match the web's features/report/sides.js and the box plots tab's head."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from dnapp.core.config import BOX_MIN_CELLS, REPORT_NAME_CHARS
from dnapp.features.report import jsfmt as F
from dnapp.features.report import stats

REST = "rest"
ARROW = {"high": " ↑", "low": " ↓", "mid": "", None: ""}
VERSUS = {"high": "higher", "low": "lower", "mid": F.NONE, None: F.NONE}
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
METHOD = (
    "Cell counts are exact: a nugget's weight is the number of cells it holds, and a side's cells "
    "are the sum of its nuggets' weights. Boxes come from the run's sampled cells, each weighted "
    "by its file's kept cells over its sampled cells, with weighted quartiles (Hazen when the "
    "weights are equal) and whiskers at the last value within 1.5 IQR."
)
NO_CELLS = "This run sampled no cells (cells_per_file = 0), so it has no boxes."


def clip(s: str, n: int = REPORT_NAME_CHARS) -> str:
    """A chart label cut to n characters with an ellipsis, as panel.js clip cuts a row name."""
    return s if len(s) <= n else s[: n - 1] + "…"


def when(text: str | None) -> str:
    """An ISO time as '30 Nov 2026, 19:22 UTC'."""
    if not text:
        return F.NONE
    d = datetime.fromisoformat(text).astimezone(UTC)
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}, {d:%H:%M} UTC"


# ---- sides (as sides.js names them) ------------------------------------------------------


def side_name(side, start: bool = False) -> str:
    """'Cluster 3', 'Clusters 2+4', or the rest of the run ('Rest of the run' at a start)."""
    if side == REST:
        return "Rest of the run" if start else "the rest of the run"
    if len(side) == 1:
        return f"Cluster {side[0]}"
    return "Clusters " + "+".join(str(c) for c in side)


def title_of(a: list[int], b) -> str:
    return f"{side_name(a)} vs {side_name(b)}"


def default_title(rid: str) -> str:
    """An untitled report's name, on its PDF and in the run's list (sides.js reportTitle)."""
    return f"Run {rid}: cluster report"


def head_line(cells: float, total: float, nuggets: int) -> str:
    """The box plots tab's head under a cluster's name (panel.js), for any side."""
    s = "" if nuggets == 1 else "s"
    return f"{F.fmt_int(cells)} cells · {F.share(cells, total)} of the run · {F.fmt_int(nuggets)} nugget{s}"


def side_label(side, cells: float, total: float) -> str:
    """The builder's live line under a side: 'Clusters 2+4: 14,273 cells, 13.3%'."""
    return f"{side_name(side, start=True)}: {F.fmt_int(cells)} cells, {F.share(cells, total)}"


def members(side, a: list[int]) -> Callable[[int], bool]:
    """Whether a cluster is on the side: in its list, or for the rest any cluster not in a."""
    if side == REST:
        held = set(a)
        return lambda c: c not in held
    held = set(side)
    return lambda c: c in held


# ---- one comparison ----------------------------------------------------------------------


def _side(P: dict, cells: dict | None, side, a: list[int], files: list[int]) -> dict:
    inside = members(side, a)
    n = stats.side_counts(P["nuggets"], inside, files)
    rows = stats.side_rows(cells, inside) if cells is not None else None
    sampled = None if rows is None else len(rows)
    head = head_line(n["cells"], n["total"], n["nuggets"])
    name = side_name(side, start=True)
    more = "" if sampled is None else f" · {F.fmt_int(sampled)} sampled"
    line = f"{name} · {head}{more}"
    # the markers chart's key, as the box plots tab's key names a side with its cells
    key = f"{name} · {F.fmt_int(n['cells'])} cells{more}"
    return {
        "side": side, "name": name, "cells": n["cells"], "total": n["total"],
        "nuggets": n["nuggets"], "sampled": sampled, "head": head,
        "label": side_label(side, n["cells"], n["total"]), "line": line, "key": key,
        "files": n["files"], "rows": rows,
    }  # fmt: skip


def _colour(P: dict, side) -> str | None:
    if side == REST:
        return None
    by = {c["cluster"]: c["color"] for c in P["clusters"]}
    return by.get(side[0])


def _markers(P, cols, w, A, B) -> list[dict]:
    out = []
    for j, label in enumerate(P["columns"]):
        x = cols[j]
        a = stats.box_stats(x[A["rows"]], w[A["rows"]])
        b = stats.box_stats(x[B["rows"]], w[B["rows"]])
        lv = stats.level(a, b)
        out.append({
            "label": label,
            "tick": clip(P["short_columns"][j]) + ARROW[lv],
            "level": lv, "a": a, "b": b,
            "a_text": F.box_label(a) if a else None,
            "b_text": F.box_label(b) if b else None,
            "row": [label, *F.middle(a), F.whiskers(a), *F.middle(b), F.whiskers(b), VERSUS[lv]],
        })  # fmt: skip
    return out


def _files(P: dict, A: dict, B: dict) -> tuple[list[dict], dict]:
    """Cells per file for each side (the bars), and the table under them: a row per file, then
    per group when the run has groups, then all files."""
    bars, rows, kinds = [], [], []
    grouped = bool(P.get("groups"))
    for f in P["files"]:
        a, of = A["files"][f["number"]]
        b, _ = B["files"][f["number"]]
        label = f"F{f['number']} {f['name']}"
        bars.append({
            "label": clip(label), "a": a, "b": b, "of": of,
            "a_text": f"{F.fmt_int(a)} · {F.share(a, of)}",
            "b_text": f"{F.fmt_int(b)} · {F.share(b, of)}",
        })  # fmt: skip
        group = [f["group"] or F.NONE] if grouped else []
        rows.append(
            [
                label,
                *group,
                F.fmt_int(of),
                F.fmt_int(a),
                F.share(a, of),
                F.fmt_int(b),
                F.share(b, of),
            ]
        )
        kinds.append("file")
    for g in P.get("groups") or []:
        a = b = of = 0
        for f in P["files"]:
            if f["group"] == g:
                fa, fo = A["files"][f["number"]]
                a, of, b = a + fa, of + fo, b + B["files"][f["number"]][0]
        rows.append(
            [
                f"Group {g}",
                "",
                F.fmt_int(of),
                F.fmt_int(a),
                F.share(a, of),
                F.fmt_int(b),
                F.share(b, of),
            ]
        )
        kinds.append("group")
    t, a, b = A["total"], A["cells"], B["cells"]
    rows.append(
        [
            "All files",
            *([""] if grouped else []),
            F.fmt_int(t),
            F.fmt_int(a),
            F.share(a, t),
            F.fmt_int(b),
            F.share(b, t),
        ]
    )
    kinds.append("all")
    head = ["File", *(["Group"] if grouped else []), "Cells in the run", "A cells", "A % of file",
            "B cells", "B % of file"]  # fmt: skip
    return bars, {"head": head, "rows": rows, "kinds": kinds}


def compare(P: dict, cells: dict | None, cols, w, units: str, a: list[int], b) -> dict:
    files = [f["number"] for f in P["files"]]
    A, B = _side(P, cells, a, a, files), _side(P, cells, b, a, files)
    notes, markers = [], []
    if cells is None:
        notes.append(NO_CELLS)
    else:
        markers = _markers(P, cols, w, A, B)
        notes += [
            # each side's sampled cells beside its exact cells, as the box plots tab's note
            (
                f"{F.fmt_int(A['sampled'])} sampled of A's {F.fmt_int(A['cells'])} cells, "
                f"{F.fmt_int(B['sampled'])} sampled of B's {F.fmt_int(B['cells'])} cells, "
                "each counted as its file's kept over sampled cells."
            ),
            f"Values: {units}.",
            "Boxes are weighted quartiles; whiskers reach the last value within 1.5 IQR.",
            "↑ or ↓: A's median is above B's upper quartile or below its lower one.",
        ]
        # the exact cells first, as the box plots tab's note for a cluster with too few sampled
        for key, s in (("A", A), ("B", B)):
            if s["sampled"] < BOX_MIN_CELLS:
                notes.append(
                    f"{key} has {F.fmt_int(s['cells'])} cells, but only "
                    f"{F.fmt_int(s['sampled'])} of the sampled cells fall in it; a box needs "
                    f"{BOX_MIN_CELLS}, so {key} has no boxes."
                )
    bars, table = _files(P, A, B)
    ends = [v for m in markers for s in (m["a"], m["b"]) if s for v in (s["lo"], s["hi"])]
    sampled = "" if cells is None else " ({} sampled)"
    summary = (
        f"A: {F.fmt_int(A['cells'])} cells{sampled.format(F.fmt_int(A['sampled']))} · "
        f"B: {F.fmt_int(B['cells'])} cells{sampled.format(F.fmt_int(B['sampled']))}"
    )
    head = ["Marker", "A median", "A Q1 to Q3", "A whiskers", "B median", "B Q1 to Q3",
            "B whiskers", "A vs B"]  # fmt: skip
    side = {
        k: {x: v for x, v in s.items() if x not in ("files", "rows", "side")}
        for k, s in (("a", A), ("b", B))
    }
    return {
        "a": a,
        "b": b,
        "title": title_of(a, b),
        "colors": {"a": _colour(P, a), "b": _colour(P, b)},
        "sides": side,
        "markers": markers,
        "x_range": [min(ends), max(ends)] if ends else None,
        "bars": bars,
        "table": table,
        "summary": summary,
        "numbers": {"head": head, "rows": [m["row"] for m in markers]},
        "notes": notes,
    }


# ---- the cover ---------------------------------------------------------------------------


def _value(v) -> str:
    if isinstance(v, list):
        return ", ".join(_value(x) for x in v)
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return F.fmt_num(v)
    return F.NONE if v is None else str(v)


def _namer(record: dict, gate: dict | None) -> Callable[[str], str]:
    """A channel's name as the app's cluster form gives it: its stain then its $PnN, "IgG
    (FJComp-Alexa Fluor 647-A)", or its $PnN alone, as the package labels a channel: from the
    run's clustered channels, else the gate's first file, else (the gate deleted) the $PnN."""
    named = {
        c["pnn"]: f"{c['pns']} ({c['pnn']})" if c.get("pns") else c["pnn"]
        for c in (gate or {}).get("channels") or []
    }
    named |= dict(zip(record.get("channels") or [], record.get("labels") or []))
    return lambda c: named.get(c, c) if isinstance(c, str) else str(c)


def _filters(fs: list[dict], name: Callable[[str], str]) -> str:
    if not fs:
        return "none"
    return "; ".join(
        f
        if isinstance(f, str)
        else f"{name(f.get('column'))} {f.get('op')} {_value(f.get('value'))}"
        for f in fs
    )


def _gate(gate: dict | None, gid: str | None) -> list[list[str]]:
    if gate is None:
        return [
            ["Gate", f"{gid or F.NONE} (deleted before this report; its settings were not kept)"]
        ]
    s = dict(gate["settings"])
    rows = [["Gate", gid]]
    if "fsc" in s or "ssc" in s:
        rows.append(["Scatter channels", f"{s.pop('fsc', F.NONE)} and {s.pop('ssc', F.NONE)}"])
    if "n_row" in s and "n_col" in s:
        rows.append(["Grid", f"{_value(s.pop('n_row'))} x {_value(s.pop('n_col'))}"])
    rows += [[k, _value(v)] for k, v in s.items()]
    return rows


def _pops(gate: dict | None, pops: list[int]) -> str:
    """A file's populations kept, each with its events when the gate's numbers were kept."""
    events = {p["pop"]: p["events"] for p in (gate or {}).get("populations", [])}
    return ", ".join(f"{p} ({F.fmt_int(events[p])})" if p in events else str(p) for p in pops)


def cover(spec: dict, record: dict, P: dict, sampled: dict) -> dict:
    run, settings = spec["run"], record.get("settings") or {}
    total = sum_weights(P)
    files_gate = {f["number"]: f for f in (spec.get("gate") or {}).get("files", [])}
    pops = spec["run"]["settings"].get("pops") or []
    per_file = stats.side_counts(P["nuggets"], lambda c: True, [f["number"] for f in P["files"]])[
        "files"
    ]
    files = []
    for f in P["files"]:
        g = files_gate.get(f["number"])
        kept = per_file[f["number"]][1]
        chosen = pops[f["number"] - 1] if 0 < f["number"] <= len(pops) else []
        files.append([
            str(f["number"]), f["name"], f["group"] or F.NONE,
            F.fmt_int(g["n_events"]) if g else F.NONE, _pops(g, chosen) or F.NONE,
            F.fmt_int(kept), F.share(kept, total),
            F.fmt_int(sampled["per_file"].get(f["number"], 0)) if sampled["n"] is not None else F.NONE,
        ])  # fmt: skip
    cpf = run["settings"].get("cells_per_file") or 0
    if sampled["n"] is None:
        boxes = "none: " + NO_CELLS[0].lower() + NO_CELLS[1:]
    else:
        boxes = (
            f"{F.fmt_int(sampled['n'])} sampled (cells_per_file {F.fmt_int(cpf)}, at most "
            f"{F.fmt_int(sampled['cap_total'])} in all on this server)"
        )
    vers = spec["versions"]
    lines = [when(spec["created"]), f"datanuggets-flow {vers['package']} · app {vers['app']}"]
    made = (record.get("versions") or {}).get("datanuggets-flow")
    if made and made != vers["package"]:
        lines.append(f"Run made with datanuggets-flow {made}")
    excluded = settings.get("exclude_channels") or []
    name = _namer(record, spec.get("gate"))
    rows = [r[:2] for r in F.clustering_rows(record) if not r[2]]
    return {
        "title": spec["title"] or default_title(run["id"]),
        "lines": lines,
        "run": [
            ["Run", run["id"] + (f": {run['title']}" if run.get("title") else "")],
            ["Made", when(run.get("created"))],
            ["Clusters", F.fmt_int(len(P["clusters"]))],
            ["Cells in the run", F.fmt_int(total)],
            ["Nuggets", F.fmt_int(len(P["nuggets"]["weight"]))],
            ["Sampled cells", boxes],
        ],
        "method": METHOD,
        "files": {
            "head": [
                "#",
                "File",
                "Group",
                "Events",
                "Populations kept",
                "Cells in the run",
                "% of the run",
                "Sampled",
            ],
            "rows": files,
        },
        "gate": _gate(spec.get("gate"), run["settings"].get("gate_id")),
        "settings": [
            *rows,
            ["Channels clustered", f"{len(P['columns'])}: " + ", ".join(P["short_columns"])],
            ["Channels left out", ", ".join(map(name, excluded)) or "none"],
            ["Transform", F.transform_row(record)],
            ["Scale", F.scale_row(record)],
            ["dn_num1", _value(settings.get("dn_num1"))],
            ["dn_num2", _value(settings.get("dn_num2"))],
            ["Seed", _value(settings.get("seed"))],
            [
                "Row filters",
                _filters(
                    run["settings"].get("row_filters") or settings.get("row_filters") or [], name
                ),
            ],
            ["Boxes", f"cells_per_file {F.fmt_int(cpf)}"],
        ],
    }


def sum_weights(P: dict) -> float:
    total = 0.0
    for w in P["nuggets"]["weight"]:
        total += w
    return total


# ---- the whole report --------------------------------------------------------------------


def build(
    spec: dict, record: dict, P: dict, cells: dict | None, step: Callable[[int], None]
) -> dict:
    """report.json: the cover and each comparison, in the request's order. step(i) runs after
    comparison i, for the job's progress and its cancel check."""
    cols, w = None, None
    per_file: dict[int, int] = {}
    if cells is not None:
        w = stats.cell_weights(P["nuggets"], cells)
        cols = [stats.column(cells["values"], j) for j in range(len(P["columns"]))]
        for f in cells["file"]:
            per_file[f] = per_file.get(f, 0) + 1
    sampled = {
        "n": None if cells is None else cells["n"],
        "cap_total": spec["cap_total"],
        "cells_per_file": spec["run"]["settings"].get("cells_per_file") or 0,
        "per_file": per_file,
    }
    units = F.plot_units(P["transform"], list(range(len(P["columns"]))))
    comparisons = []
    for i, c in enumerate(spec["comparisons"]):
        comparisons.append(compare(P, cells, cols, w, units, c["a"], c["b"]))
        step(i)
    head = cover(spec, record, P, sampled)
    del sampled["per_file"]
    return {
        "schema": 1,
        "id": spec["pid"],
        "run_id": spec["run"]["id"],
        "title": spec["title"],
        "created": spec["created"],
        "created_text": when(spec["created"]),
        "versions": spec["versions"],
        "sampled": sampled,
        "units": units,
        "cover": head,
        "comparisons": comparisons,
    }
