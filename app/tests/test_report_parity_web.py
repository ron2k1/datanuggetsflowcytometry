"""A report's numbers equal the box plots tab's: the server's port (features/report: stats.py,
jsfmt.py, numbers.py) against the web's own code run in Node (cluster-panel/stats.js and
numbers.js, shared/format.js, cofactor.js and clustering.js, report/sides.js), on the public PBMC
runs r3 and r7. Every float is compared to the last bit and every string exactly: each cluster
against the rest of the run, clusters against clusters, the counts and head lines, the labels
beside the boxes and the table rows, the units and the clustering rows of the cover, and the
number formats over about 2,000 values, the ties and edge cases among them. Skips without Node."""

from __future__ import annotations

import math
import re

import numpy as np
import pytest

from dnapp.features.report import jsfmt as F
from dnapp.features.report import numbers, stats
from webjs import NODE, WEB, fixture, node_runner, same

pytestmark = pytest.mark.skipif(NODE is None, reason="node isn't installed")
RUNS = ("r3", "r7")
SETS = [([2, 4], "rest"), ([1], [3]), ([5, 6], [7, 8]), ([1, 2, 3], [4]), ([8], "rest")]


@pytest.fixture(scope="module")
def js(tmp_path_factory):
    return node_runner(
        tmp_path_factory.mktemp("web"),
        {
            "stats": "features/cluster-panel/stats.js",
            "num": "features/cluster-panel/numbers.js",
            "fmt": "shared/format.js",
            "cof": "shared/cofactor.js",
            "clu": "shared/clustering.js",
            "sides": "features/report/sides.js",
        },
    )


@pytest.fixture(scope="module")
def runs():
    """Per run: the plot and cells payloads, the weights and columns as the worker builds them."""
    out = {}
    for rid in RUNS:
        P, X = fixture(f"GET__runs__{rid}__plot.json"), fixture(f"GET__runs__{rid}__cells.json")
        w = stats.cell_weights(P["nuggets"], X)
        cols = [stats.column(X["values"], j) for j in range(len(P["columns"]))]
        units = F.plot_units(P["transform"], list(range(len(P["columns"]))))
        out[rid] = {"P": P, "X": X, "w": w, "cols": cols, "units": units}
    return out


def _compare(r, a, b):
    return numbers.compare(r["P"], r["X"], r["cols"], r["w"], r["units"], a, b)


def test_each_cluster_against_the_rest_equals_the_box_plots_tab(js, runs):
    got = js(
        """
        const out = {};
        for (const rid of IN.runs) {
          const P = JSON.parse(readFileSync(`${IN.fix}/GET__runs__${rid}__plot.json`, 'utf8'));
          const X = JSON.parse(readFileSync(`${IN.fix}/GET__runs__${rid}__cells.json`, 'utf8'));
          const w = stats.cellWeights(P, X);
          const cols = P.columns.map((_, j) => Float64Array.from(X.values, r => r[j]));
          out[rid] = P.clusters.map(({ cluster: c }) => {
            const B = cols.map(col => stats.boxes(P, X, col, c, w));
            const n = stats.counts(P, c);
            return {
              c, n: B[0].n, restN: B[0].restN,
              all: B.map(b => b.all), rest: B.map(b => b.rest),
              level: B.map(b => stats.level(b.all, b.rest)),
              labels: B.map(b => [b.all && num.boxLabel(b.all), b.rest && num.boxLabel(b.rest)]),
              rows: num.markerRows(P.columns, B),
              cells: n.cells, total: n.total, nuggets: n.nuggets, head: sides.headLine(n),
            };
          });
        }
        return out;
        """,
        {"runs": list(RUNS), "fix": str(WEB / "fixtures")},
    )
    checked = 0
    for rid in RUNS:
        r = runs[rid]
        for want in got[rid]:
            c = _compare(r, [want["c"]], "rest")
            A, B, ms = c["sides"]["a"], c["sides"]["b"], c["markers"]
            assert (A["sampled"], B["sampled"]) == (want["n"], want["restN"])
            same([m["a"] for m in ms], want["all"], f"{rid} c{want['c']} all")
            same([m["b"] for m in ms], want["rest"], f"{rid} c{want['c']} rest")
            assert [m["level"] for m in ms] == want["level"]
            assert [[m["a_text"], m["b_text"]] for m in ms] == want["labels"]
            # the PDF's table row holds the screen's row, with each side's whiskers added
            assert [m["row"][:3] + m["row"][4:6] for m in ms] == want["rows"]
            same(
                [A["cells"], A["total"], A["nuggets"]],
                [want["cells"], want["total"], want["nuggets"]],
            )
            assert A["head"] == want["head"]
            checked += len(ms) * 2
    assert checked > 500  # r3 and r7: 8 clusters each, every marker, the cluster and the rest


def test_clusters_against_clusters_follow_the_same_rules_on_their_cells(js, runs):
    got = js(
        """
        const out = {};
        for (const rid of IN.runs) {
          const P = JSON.parse(readFileSync(`${IN.fix}/GET__runs__${rid}__plot.json`, 'utf8'));
          const X = JSON.parse(readFileSync(`${IN.fix}/GET__runs__${rid}__cells.json`, 'utf8'));
          const w = stats.cellWeights(P, X);
          const cols = P.columns.map((_, j) => Float64Array.from(X.values, r => r[j]));
          out[rid] = IN.sets.map(([a, b]) => {
            const has = sides.inSide(b, a);
            const pick = inside => { const idx = []; for (let i = 0; i < X.n; i++) if (inside(X.cluster[i])) idx.push(i); return idx; };
            const ia = pick(c => a.includes(c)), ib = pick(has);
            const box = (idx, col) => stats.boxStats(idx.map(i => col[i]), idx.map(i => w[i]));
            const na = sides.sideCounts(P, a, a), nb = sides.sideCounts(P, b, a);
            return {
              a: cols.map(col => box(ia, col)), b: cols.map(col => box(ib, col)),
              na: ia.length, nb: ib.length,
              counts: [na.cells, na.total, na.nuggets, nb.cells, nb.nuggets],
              files: [na.files, nb.files],
              labels: [sides.sideLabel(P, a, a), sides.sideLabel(P, b, a)],
              heads: [sides.headLine(na), sides.headLine(nb)],
              title: sides.titleOf(a, b),
            };
          });
        }
        return out;
        """,
        {"runs": list(RUNS), "fix": str(WEB / "fixtures"), "sets": SETS},
    )
    for rid in RUNS:
        r = runs[rid]
        for (a, b), want in zip(SETS, got[rid]):
            c = _compare(r, a, b)
            A, B = c["sides"]["a"], c["sides"]["b"]
            same([m["a"] for m in c["markers"]], want["a"], f"{rid} {a}")
            same([m["b"] for m in c["markers"]], want["b"], f"{rid} {b}")
            assert (A["sampled"], B["sampled"]) == (want["na"], want["nb"])
            same([A["cells"], A["total"], A["nuggets"], B["cells"], B["nuggets"]], want["counts"])
            for bar, fa, fb in zip(c["bars"], *want["files"]):
                same([bar["a"], bar["b"], bar["of"]], [fa["count"], fb["count"], fa["of"]])
            assert [A["label"], B["label"]] == want["labels"]
            assert [A["head"], B["head"]] == want["heads"]
            assert c["title"] == want["title"]


def test_the_head_line_is_the_box_plots_tabs_own_template():
    """sides.js headLine (which numbers.head_line follows) is the template panel.js prints under a
    cluster's name, character for character."""
    template = "${fmtInt(n.cells)} cells · ${share(n.cells, n.total)} of the run · ${fmtInt(n.nuggets)} nugget${n.nuggets === 1 ? '' : 's'}"
    panel = (WEB / "features/cluster-panel/panel.js").read_text(encoding="utf-8")
    side = (WEB / "features/report/sides.js").read_text(encoding="utf-8")
    assert template in panel
    assert template in side


def test_units_and_clustering_rows_equal_the_pages(js, runs):
    """The markers' units (cofactor.js plotUnits) and the cover's clustering rows (clustering.js
    clusteringRows, the Record tab's), for both runs."""
    got = js(
        """
        return IN.runs.map(rid => {
          const P = JSON.parse(readFileSync(`${IN.fix}/GET__runs__${rid}__plot.json`, 'utf8'));
          const R = JSON.parse(readFileSync(`${IN.fix}/GET__runs__${rid}.json`, 'utf8'));
          const all = P.columns.map((_, j) => j);
          return { units: cof.plotUnits(P, all), one: all.map(j => cof.plotUnits(P, [j])),
                   rows: clu.clusteringRows(R.record), why: cof.cofactorWhy(cof.runTransform(R.record) || { name: 'none' }) };
        });
        """,
        {"runs": list(RUNS), "fix": str(WEB / "fixtures")},
    )
    for rid, want in zip(RUNS, got):
        P, record = runs[rid]["P"], fixture(f"GET__runs__{rid}.json")["record"]
        assert runs[rid]["units"] == want["units"]
        assert [F.plot_units(P["transform"], [j]) for j in range(len(P["columns"]))] == want["one"]
        assert F.clustering_rows(record) == want["rows"]
        assert F.cofactor_why(F.run_transform(record) or {"name": "none"}) == want["why"]


TIES = [
    0.125, 1.0005, 2.5, -2.5, 99.95, 99.995, 999.5, 9999.5, 12345.5, -12345.5, 0.5, 1.5, -0.5,
    0.05, 0.0005, 1.005, 2.675, 1e-7, 1.234e-5, 0.00001234, 1e21, 1e-21, 123456789.5, 0.1, 0.3,
    -0.0, 0.0, 100.0, 99.5, 99.4999, 1e4, 9999.4999, 1e16, 2**53 + 2.0, 5e-324, 1.7976931348623157e308,
    49.95, 0.95, 0.995, 1234.5678, -1234.5, 7.0, -7.0, 1000.25, 33.333333333333336,
]  # fmt: skip


def _sweep(runs) -> list[float]:
    vals = list(TIES)
    for rid in RUNS:  # every box value of the real runs
        r = runs[rid]
        for m in _compare(r, [1], "rest")["markers"]:
            for s in (m["a"], m["b"]):
                if s:
                    vals += [s["q1"], s["median"], s["q3"], s["lo"], s["hi"]]
    rng = np.random.default_rng(20261130)
    mags = 10.0 ** rng.uniform(-8, 22, 600)
    vals += [float(v) for v in mags * rng.choice([-1.0, 1.0], 600)]
    vals += [
        round(float(v), int(d))
        for v, d in zip(rng.uniform(-2e4, 2e4, 400), rng.integers(0, 5, 400))
    ]
    vals += [float(v) for v in rng.integers(-(10**7), 10**7, 200)]
    vals += [float(v) / 1000 for v in rng.integers(-(10**6), 10**6, 200)]  # cell weights' fractions
    return vals


def test_number_formats_equal_format_js_and_numbers_js(js, runs):
    vals = _sweep(runs)
    assert len(vals) > 1800
    got = js(
        """
        return IN.map(s => {
          const v = Number(s);
          const fin = Number.isFinite(v);
          return [fmt.fmtNum(v), fmt.fmtPct(v), fmt.fmtInt(v), fin ? num.boxLabel({ median: v, q1: v / 3, q3: -v }) : null];
        });
        """,
        [repr(v) for v in vals],
    )
    for v, (n, p, i, label) in zip(vals, got):
        assert F.fmt_num(v) == n, ("fmtNum", v)
        assert F.fmt_pct(v) == p, ("fmtPct", v)
        assert F.fmt_int(v) == i, ("fmtInt", v)
        if label is not None:
            assert F.box_label({"median": v, "q1": v / 3, "q3": -v}) == label, ("boxLabel", v)
    assert js("return [fmt.fmtNum(null), fmt.fmtPct(null), fmt.fmtInt(null)];") == [
        F.fmt_num(None), F.fmt_pct(None), F.fmt_int(None),
    ]  # fmt: skip


def test_shares_divide_in_the_screens_order(js, runs):
    """share(a, b) is fmtPct(100 * a / b), in that order, so a percentage rounds as on screen."""
    P = runs["r3"]["P"]
    pairs = [[f, t] for f in P["nuggets"]["weight"][:300] for t in (107581.0, 3.0, 7.0)]
    got = js("return IN.map(([a, b]) => fmt.fmtPct((100 * a) / b));", pairs)
    assert [F.share(a, b) for a, b in pairs] == got
    assert not any(math.isnan(a) for a, _ in pairs)
    assert re.fullmatch(r"\d+\.\d%", got[0])
