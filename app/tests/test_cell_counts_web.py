"""Cell counts lead on the plot, run in Node on the public PBMC fixtures r3 and r7 (cellkit.py): a
cluster's cells are the sum of its nuggets' weights (shared/cells.js), in the Nuggets and the Cells
views alike, with their share of the run's cells beside them and the nuggets, or the sampled
cells, second. Checked here: the totals, the legend's rows, tooltips and summary as clusters are
hidden or isolated, the plot's header, its hover label and the point card. The references are the
payloads' own numbers summed in Python. The tests skip where Node isn't installed."""

from __future__ import annotations

import json
import re
from decimal import ROUND_HALF_UP, Decimal

import pytest

from cellkit import NBSP, NODE, fixture, fmt, node_js, pct, ref, sampled

pytestmark = pytest.mark.skipif(NODE is None, reason="node isn't installed")
TOTAL = 107581  # the four files' kept cells, as Compare counts them
# A number followed by a breaking space and a word: every number is glued to its word instead.
LOOSE = re.compile(r"\d [a-z]")


def shown(cells: float, pts: str) -> str:
    """shownText's words for cells of r7's 107,581 and pts ('1,000 nuggets', '8,000 sampled'),
    each number glued to the word after it."""
    return f"{fmt(cells)}{NBSP}of 107,581{NBSP}cells shown ({pts.replace(' ', NBSP)})"


@pytest.fixture(scope="module")
def js(tmp_path_factory):
    return node_js(tmp_path_factory)


@pytest.mark.parametrize("run", ["r3", "r7"])
def test_cell_totals_are_the_sums_of_nugget_weights_and_match_compare(js, run):
    """Each cluster's cells and its cells in each file are Compare's counts, and they add up to the
    files' kept cells. A second call returns the same totals, not a second pass."""
    p = "P3" if run == "r3" else "P7"
    got = js(
        f"const T = cells.cellTotals({p}.nuggets);"
        f" return {{ total: T.total, nuggets: T.nuggets, same: cells.cellTotals({p}.nuggets) === T,"
        " byCluster: [...T.byCluster].map(([c, v]) => [c, v.cells, v.nuggets]),"
        " byFile: [...T.byFile],"
        " byClusterFile: [...T.byClusterFile].map(([c, m]) => [c, [...m]]) };"
    )
    c = fixture(f"GET__runs__{run}__compare.json")
    r = ref(run)
    ks = [x["cluster"] for x in c["clusters"]]
    assert got["same"] is True
    assert got["total"] == sum(f["cells"] for f in c["files"]) == TOTAL
    assert got["nuggets"] == fixture(f"GET__runs__{run}__plot.json")["nuggets"]["n"]
    by = {k: (cells, n) for k, cells, n in got["byCluster"]}
    for j, k in enumerate(ks):
        assert by[k] == (sum(row[j] for row in c["counts"]), r["nuggets"][k])
    per = {k: dict(m) for k, m in got["byClusterFile"]}
    for i, f in enumerate(c["files"]):
        for j, k in enumerate(ks):
            assert per[k].get(f["number"], 0) == c["counts"][i][j]
    assert dict(got["byFile"]) == {f["number"]: f["cells"] for f in c["files"]}


def test_the_cells_view_keeps_the_exact_cell_counts(js):
    """The Cells view's points are a sample: its point counts are not cells, so its model carries
    the same cell totals as the Nuggets view's."""
    got = js(
        "const a = makeModel(P7, null, 'nuggets'), b = makeModel(P7, X7, 'cells');"
        " const f = M => [...M.cellTotals.byCluster].map(([c, v]) => [c, v.cells]);"
        " return { src: [a.src, b.src], a: f(a), b: f(b), total: [a.cellTotals.total, b.cellTotals.total],"
        " points: [[...a.counts], [...b.counts]] };"
    )
    assert got["src"] == ["nuggets", "cells"]
    assert got["a"] == got["b"] and got["total"] == [TOTAL, TOTAL]
    assert dict(got["points"][0]) == ref("r7")["nuggets"]
    assert dict(got["points"][1]) == sampled("r7")


def test_shown_text_counts_the_cells_of_the_clusters_drawn(js):
    """Cells first, then the points drawn: nuggets, or the sampled cells in the Cells view. Leaving
    a cluster out takes exactly its cells and its points off."""
    got = js(
        "const a = makeModel(P7, null, 'nuggets'), b = makeModel(P7, X7, 'cells'), T = a.cellTotals;"
        " const all = [1, 2, 3, 4, 5, 6, 7, 8], no3 = all.filter(c => c !== 3);"
        " return [cells.shownText(T, all, a.counts, 'nuggets'), cells.shownText(T, no3, a.counts, 'nuggets'),"
        " cells.shownText(T, all, b.counts, 'cells'), cells.shownText(T, [6], a.counts, 'nuggets'),"
        " cells.share(1, 8), cells.share(1, 0)];"
    )
    r, s = ref("r7"), sampled("r7")
    assert got[0] == shown(TOTAL, "1,000 nuggets")
    assert got[1] == shown(TOTAL - r["cells"][3], f"{fmt(1000 - r['nuggets'][3])} nuggets")
    assert got[2] == shown(TOTAL, f"{fmt(sum(s.values()))} sampled")
    assert got[3] == shown(r["cells"][6], f"{r['nuggets'][6]} nuggets")
    assert not any(LOOSE.search(t) for t in got[:4])
    assert got[4:] == ["12.5%", "–"]


@pytest.mark.parametrize("src", ["nuggets", "cells"])
def test_legend_rows_lead_with_cells_and_their_share(js, src):
    """Each row: the cluster's cells and share of the run, the same in both views, in two parts
    that each stay whole; its tooltip adds the nuggets, and in the Cells view the sampled cells.
    The rows run in cluster order. The caption over them is hidden from screen readers, which
    read the rows' own word."""
    got = js(f"return rows(makeModel(P7, X7, '{src}'), legendState());")
    r, s = ref("r7"), sampled("r7")
    assert [x["name"] for x in got["rows"]] == [f"Cluster {c}" for c in range(1, 9)]
    for c, row in enumerate(got["rows"], start=1):
        cells, share = fmt(r["cells"][c]), pct(r["cells"][c], TOTAL)
        assert row["cnt"] == f"{cells} cells · {share}"
        assert row["parts"] == [f"{cells} cells", f"· {share}"] and row["word"] == [" cells"]
        facts = f"{cells} cells ({share} of the run's 107,581), {fmt(r['nuggets'][c])} nuggets"
        if src == "cells":
            facts += f", {fmt(s[c])} sampled"
        assert row["title"].startswith(f"Cluster {c}: {facts}. Click to ")
        assert row["cntTitle"] == facts
    pts = "1,000 nuggets" if src == "nuggets" else f"{fmt(sum(s.values()))} sampled"
    assert got["sum"] == f"{shown(TOTAL, pts)} · 8{NBSP}of 8{NBSP}clusters"
    assert got["list"] == "legend"
    assert got["cap"]["text"] == "cells · % of run" and "on" not in got["cap"]["cls"].split()
    assert got["cap"]["hidden"] == "true"


def test_legend_summary_follows_hidden_and_isolated_clusters(js):
    """Hiding a cluster takes its cells off the summary; with others hidden, the selection (and
    the cluster under the pointer) is what is shown. A selection that only highlights changes
    nothing but its count. No number in it can wrap away from its word."""
    got = js(
        "const M = makeModel(P7, null, 'nuggets');"
        " return [legendState({ hidden: [3] }), legendState({ hidden: [3, 8] }),"
        " legendState({ others: 'hide', sel: [3, 8] }), legendState({ others: 'hide', sel: [3], hover: 5 }),"
        " legendState({ sel: [3] })].map(st => rows(M, st).sum);"
    )
    r = ref("r7")

    def summary(cs, n_sel=0):
        cells, nug = sum(r["cells"][c] for c in cs), sum(r["nuggets"][c] for c in cs)
        tail = f" · {n_sel}{NBSP}selected" if n_sel else ""
        return f"{shown(cells, f'{fmt(nug)} nuggets')} · {len(cs)}{NBSP}of 8{NBSP}clusters{tail}"

    every = set(range(1, 9))
    assert got == [
        summary(sorted(every - {3})),
        summary(sorted(every - {3, 8})),
        summary([3, 8], 2),
        summary([3, 5], 1),
        summary(sorted(every), 1),
    ]
    assert not any(LOOSE.search(t) for t in got)


def short(v: int) -> str:
    """A legend row's cells: exact below a million, else in millions to one decimal, rounded as
    JavaScript's toFixed rounds the double v / 1e6 (half up)."""
    if v < 1_000_000:
        return fmt(v)
    return f"{Decimal(v / 1e6).quantize(Decimal('0.1'), ROUND_HALF_UP)}M"


def test_a_legend_of_millions_keeps_the_word_and_shortens_the_number(js):
    """r7's weights times 100: its largest cluster holds 3,284,100 cells. A row of a million cells
    or more gives them in millions with the word kept ('3.3M cells'), a smaller one exactly; each
    tooltip keeps the exact count, and the caption stays for the 280px inspector only."""
    got = js(
        "const P = { ...P7, nuggets: { ...P7.nuggets, weight: P7.nuggets.weight.map(w => w * 100) } };"
        " return rows(makeModel(P, null, 'nuggets'), legendState());"
    )
    r = ref("r7")
    assert got["list"] == "legend"
    assert got["rows"][2]["cnt"] == f"3.3M cells · {pct(r['cells'][3], TOTAL)}"
    big = [c for c in range(1, 9) if r["cells"][c] * 100 >= 1_000_000]
    assert big and len(big) < 8  # both kinds of row
    for c, row in enumerate(got["rows"], start=1):
        v = r["cells"][c] * 100
        assert row["cnt"] == f"{short(v)} cells · {pct(r['cells'][c], TOTAL)}"
        assert row["word"] == [" cells"]
        assert row["cntTitle"].startswith(f"{fmt(v)} cells (")
    assert "on" not in got["cap"]["cls"].split() and got["cap"]["hidden"] == "true"


def test_plot_header_says_what_the_legend_says(js):
    """The header's count leads with the same words as the legend's summary in every state, then
    the run's K."""
    got = js(
        "const out = [];"
        " for (const M of [makeModel(P7, null, 'nuggets'), makeModel(P7, X7, 'cells')])"
        "   for (const o of [{}, { hidden: [3] }, { others: 'hide', sel: [3, 8] }, { others: 'hide', sel: [3], hover: 5 },"
        "     { others: 'own', sel: [2] }, { others: 'hide' }]) {"
        "     const st = legendState(o);"
        "     out.push([fig.countText(M, st, P7.k), rows(M, st).sum, fig.drawnOf(M, st)]); }"
        " return out;"
    )
    for head, summary, drawn in got:
        assert head == f"{summary.split(' · ')[0]} · k{NBSP}={NBSP}8"
        assert summary.split(" · ")[1] == f"{len(drawn)}{NBSP}of 8{NBSP}clusters"
    assert got[2][2] == [3, 8] and got[3][2] == [3, 5] and got[1][2] == [1, 2, 4, 5, 6, 7, 8]
    assert got[0][0] == f"{shown(TOTAL, '1,000 nuggets')} · k{NBSP}={NBSP}8"


def test_hover_label_gives_a_nuggets_cells(js):
    """'Nugget 417 · 12 cells', '1 cell' for one; a sampled cell is named by its event."""
    got = js(
        "const draw = src => { const M = makeModel(P7, X7, src);"
        "   const st = { view: '2d', axes: ['p0', 'p1', 'p2'], units: 'orig', hidden: new Set(), sel: new Set(),"
        "     hover: null, others: 'grey', colorBy: 'cluster', pointScale: 1, sizeW: true, camera: null,"
        "     drag3d: 'turntable', boxArmed: false };"
        "   const f = fig.figure(M, st, P7.files, 'r7'); return { on: f.parts.on, text: f.data[1].text }; };"
        " return [draw('nuggets'), draw('cells')];"
    )
    n = fixture("GET__runs__r7__plot.json")["nuggets"]
    x = fixture("GET__runs__r7__cells.json")
    nug, cel = got
    assert len(nug["on"]) == 1000
    ones = 0
    for i, t in zip(nug["on"], nug["text"], strict=True):
        w = n["weight"][i]
        ones += w == 1
        word = "cell" if w == 1 else "cells"
        assert f"<br>Nugget {fmt(n['nugget0'][i] + 1)} · {fmt(w)} {word}<br>" in t
    assert ones > 0
    for i, t in zip(cel["on"][:50], cel["text"][:50], strict=True):
        assert f"<br>Event {fmt(x['row0'][i] + 1)}<br>" in t and "cell" not in t


def test_point_card_names_its_clusters_cells(js):
    """Three lines under the point's name: its cluster, the cluster's cells in the point's file
    of that file's kept cells (and of all its events, which the live plot payload gives per file;
    the fixture's are taken from the gate g1 r7 was made on), then the cluster's cells in the run
    of the run's, each share beside it. Nuggets and sampled cells alike."""
    gate = {f["name"]: f["n_events"] for f in fixture("GET__flow__gates__g1.json")["files"]}
    got = js(
        f"const EVENTS = {json.dumps(gate)};"
        " P7.files.forEach(f => { f.events = EVENTS[f.name]; });"
        " const out = [];"
        " for (const [M, rows] of [[makeModel(P7, null, 'nuggets'), [0, 500]], [makeModel(P7, X7, 'cells'), [0, 1500]]])"
        "   for (const i of rows) { const card = pointCard(P7, M, i, { drawn: ['p0', 'p1'], color: '#000000',"
        "     onClose() {}, onBoxPlots() {}, onCells() {} });"
        "     out.push([M.cluster[i], M.file[i], byClass(byClass(card, 'pc-title')[0], 'muted').map(n => n.textContent)]); }"
        " return out;"
    )
    r = ref("r7")
    names = {f["number"]: f["name"] for f in fixture("GET__runs__r7__plot.json")["files"]}
    of_file = {f: sum(r["per"][c].get(f, 0) for c in r["per"]) for f in names}
    for c, f, lines in got:
        in_f, kept, events = r["per"][c].get(f, 0), of_file[f], gate[names[f]]
        in_c = r["cells"][c]
        assert lines == [
            f"Cluster {c}",
            f"In this file: {fmt(in_f)} of {fmt(kept)} kept cells (of {fmt(events)} events) · "
            + pct(in_f, kept),
            f"In the run: {fmt(in_c)} of {fmt(TOTAL)} kept cells · {pct(in_c, TOTAL)}",
        ]
    # 190.fcs: 26,878 of its 71,106 events were kept
    assert (of_file[1], gate["190.fcs"]) == (26878, 71106)


def test_point_card_note_says_the_app_applies_no_compensation(js):
    """R2.3: the note under the card's table, for a nugget and for a sampled cell, says the app
    applies no compensation of its own, right for a file exported compensated and for one that
    was not, and no longer calls the file's values uncompensated."""
    got = js(
        "const out = [];"
        " for (const [M, i] of [[makeModel(P7, null, 'nuggets'), 0], [makeModel(P7, X7, 'cells'), 0]]) {"
        "   const card = pointCard(P7, M, i, { drawn: ['p0', 'p1'], color: '#000000', onClose() {}, onBoxPlots() {}, onCells() {} });"
        "   out.push(byClass(card, 'pc-note')[0].textContent); }"
        " return out;"
    )
    comp = (
        " The app applies no compensation of its own: values the file holds compensated, such as"
        " FlowJo’s FJComp channels, stay compensated, and values it holds uncompensated stay"
        " uncompensated."
    )
    nugget, cell = got
    for note in got:
        assert note.endswith(comp) and "(uncompensated)" not in note
    assert (
        "the nugget’s center on the scale of the .fcs file’s values, as stored; its cells" in nugget
    )
    assert "the value the run read for this event from the .fcs file, as stored;" in cell
