"""Cell counts lead on the box plots tab and Compare, run in Node on the public PBMC fixture r7
(cellkit.py). The box plots give each row's exact cells (the sum of its nuggets' weights) with the
sampled cells behind its box second, labelled as sampled; Compare gives the cells before each
share, sums them in an All samples row, and counts each group's cells. The references are the
payloads' own numbers summed in Python. The tests skip where Node isn't installed."""

from __future__ import annotations

import pytest

from cellkit import NODE, fixture, fmt, node_js, pct, ref

pytestmark = pytest.mark.skipif(NODE is None, reason="node isn't installed")
TOTAL = 107581
HOVER_POINTS = 24  # shared/config.js BOX_HOVER_POINTS: each box's hover label, this many times

# panel(c, X): r7's box plots of cluster c from the sampled cells X, drawn into a stand-in box: its
# Plotly draws (the last trace's hover text, the row names and the heads over the plot area),
# tables, notes, head and key.
PANEL = """
const colors = new Map(P7.clusters.map(x => [x.cluster, x.color]));
const panel = (c, X) => {
  plotly.length = 0;
  const box = new Fake('div');
  renderPanel(box, { P: P7, st: { boxMarker: 0 }, cluster: c, color: k => colors.get(k), cells: X, cellsWhy: null,
    column: j => Float64Array.from(X.values, r => r[j]), label: (j, short) => (short ? P7.short_columns[j] : P7.columns[j]),
    units: 'arcsinh', tools: [] });
  const tables = byTag(box, 'table').map(t => byTag(t, 'tr').map(tr => tr.kids.map(k => [k.textContent, k.attrs.title || null])));
  return { draws: plotly.map(d => ({ text: d.data.at(-1).text || null, ticks: d.layout.yaxis.ticktext || null,
      heads: (d.layout.annotations || []).filter(a => a.yref === 'paper').map(a => a.text) })),
    tables, notes: byClass(box, 'note').map(n => n.textContent), sub: byClass(box, 'cp-sub')[0].textContent,
    key: byClass(box, 'ki').map(k => k.textContent) };
};
"""


@pytest.fixture(scope="module")
def js(tmp_path_factory):
    return node_js(tmp_path_factory)


def groups_of(run: str) -> dict[str, list[int]]:
    p = fixture(f"GET__runs__{run}__plot.json")
    return {g: [f["number"] for f in p["files"] if f["group"] == g] for g in p["groups"]}


def test_box_plots_lead_with_exact_cells_and_keep_the_sampled_second(js):
    """r7's cluster 3 by group: the one-marker chart's rows are named with their exact cells in
    brackets, under a head that says so (the word once, so a narrow chart keeps its boxes), its
    table gives Cells (exact) beside Sampled, and every box's hover ends with both."""
    got = js(PANEL + "return panel(3, X7);")
    r, x = ref("r7"), fixture("GET__runs__r7__cells.json")
    grp = groups_of("r7")
    cells3, k = r["cells"][3], HOVER_POINTS
    gcells = {g: sum(r["per"][3].get(f, 0) for f in fs) for g, fs in grp.items()}
    rest = TOTAL - cells3
    in3 = [i for i, c in enumerate(x["cluster"]) if c == 3]
    n3, n_rest = len(in3), x["n"] - len(in3)
    gn = {g: sum(1 for i in in3 if x["file"][i] in fs) for g, fs in grp.items()}
    assert got["sub"] == f"{fmt(cells3)} cells · {pct(cells3, TOTAL)} of the run · 155 nuggets"
    assert got["key"] == [
        f"Cluster 3 · {fmt(cells3)} cells",
        f"Rest of the run · {fmt(rest)} cells",
    ]
    _, markers, one = got["draws"]
    assert markers["text"][0].endswith(f"<br>{fmt(cells3)} cells · {fmt(n3)} sampled")
    assert markers["text"][k].endswith(f"<br>{fmt(rest)} cells · {fmt(n_rest)} sampled")
    # each row: its exact cells, then the sampled cells its box is drawn from, named by the head
    assert one["ticks"] == [
        f"Cluster 3 ({fmt(cells3)} · {fmt(n3)})",
        *(f"{g} ({fmt(gcells[g])} · {fmt(gn[g])})" for g in grp),
        f"Rest of the run ({fmt(rest)} · {fmt(n_rest)})",
    ]
    assert one["heads"] == ["Median [Q1, Q3]", "Name (cells · sampled)"]
    # the markers chart's note gives each sampled count beside the exact cells it was drawn from
    assert any(
        t.startswith(
            f"{fmt(n3)} sampled of the cluster's {fmt(cells3)} cells, {fmt(n_rest)} sampled of "
            f"the rest's {fmt(rest)} cells, each counted as its file's kept over sampled cells. "
        )
        for t in got["notes"]
    )
    assert markers["heads"] == ["Median [Q1, Q3]"]
    ends = [f"{fmt(cells3)} cells · {fmt(n3)} sampled"]
    ends += [f"{fmt(gcells[g])} cells · {fmt(gn[g])} sampled" for g in grp]
    ends += [f"{fmt(rest)} cells · {fmt(n_rest)} sampled"]
    assert [one["text"][i * k].rsplit("<br>", 1)[1] for i in range(len(ends))] == ends
    head, *body = got["tables"][1]
    assert [h for h, _ in head] == ["", "Cells", "Sampled", "Median", "Q1 to Q3", "Whiskers"]
    assert [[row[0][0], row[1][0], row[2][0]] for row in body] == [
        ["Cluster 3", fmt(cells3), fmt(n3)],
        *([g, fmt(gcells[g]), fmt(gn[g])] for g in grp),
        ["Rest of the run", fmt(rest), fmt(n_rest)],
    ]


def test_box_plots_say_a_clusters_cells_when_too_few_were_sampled(js):
    """r7's sampled cells with only four of cluster 3's kept: no boxes, and the note gives the
    cluster's cells before the sample's four."""
    got = js(
        PANEL + "const keep = []; let k = 0;"
        " for (let i = 0; i < X7.n; i++) if (X7.cluster[i] !== 3 || k++ < 4) keep.push(i);"
        " const X = { ...X7, n: keep.length, cluster: keep.map(i => X7.cluster[i]), file: keep.map(i => X7.file[i]),"
        "   values: keep.map(i => X7.values[i]) };"
        " return panel(3, X).notes;"
    )
    cells3 = fmt(ref("r7")["cells"][3])
    want = (
        f"Cluster 3 has {cells3} cells, but only 4 of the sampled cells fall in it; a box needs 5."
    )
    assert want in got


# Compare's view of r7 in fixture mode, drawn into a stand-in body once its four charts are drawn.
COMPARE = """
const { mount } = await import('./features/compare/index.js');
mount();
const body = new Fake('div');
views.viewFor('compare').render(body, 'compare:r7');
await settle(() => plotly.length >= 4);
const cellsOf = tr => tr.kids.map(k => [k.textContent, k.attrs.title || null]);
const tables = () => byTag(body, 'table');
const sample = () => { const t = tables()[0];
  return { body: byTag(byTag(t, 'tbody')[0], 'tr').map(cellsOf), foot: byTag(byTag(t, 'tfoot')[0], 'tr').map(cellsOf) }; };
"""


def test_compare_leads_with_cells(js):
    """The head counts the run's cells; each sample x cluster hover gives the cells first; the
    table opens on Percent, its All samples row sums the clusters' cells, and in Percent each
    share's title gives its cells; the groups' bars and table and the marker means give each
    group's cells."""
    got = js(
        COMPARE + "const pc = sample();"
        " const seg = find(body, k => k.attrs['aria-label'] === 'Table shows')[0];"
        " const opened = byTag(seg, 'button').map(b => [b.textContent, b.attrs['aria-pressed']]);"
        " byTag(seg, 'button')[1].ls.click[0]();"
        " return { opened, sub: byClass(body, 'doc-sub')[0].textContent, pc, counts: sample(),"
        "   groups: byTag(tables()[1], 'tr').map(cellsOf),"
        "   draws: plotly.map(d => d.data.map(t => t.text)) };"
    )
    c = fixture("GET__runs__r7__compare.json")
    ks = [x["cluster"] for x in c["clusters"]]
    col = [sum(row[j] for row in c["counts"]) for j in range(len(ks))]
    assert got["opened"] == [["Percent", "true"], ["Counts", "false"]]
    assert got["sub"].startswith("4 samples, 107,581 cells, k = 8. ")
    for i, row in enumerate(got["pc"]["body"]):
        assert [t for _, t in row[3:]] == [f"{fmt(n)} cells" for n in c["counts"][i]]
    assert [t for t, _ in got["pc"]["foot"][0][:3]] == ["All samples", "–", "107,581"]
    assert [t for t, _ in got["counts"]["foot"][0]] == [
        "All samples",
        "–",
        "107,581",
        *map(fmt, col),
    ]
    heat, bars, gbars, mheat = got["draws"]
    for i, f in enumerate(c["files"]):
        for j, k in enumerate(ks):
            lead = f"F{f['number']} {f['name']}<br>Cluster {k}: {fmt(c['counts'][i][j])} cells ("
            assert heat[0][i][j].startswith(lead) and heat[0][i][j].endswith("% of the sample)")
            assert bars[j][i].startswith(lead) and bars[j][i].endswith("% of the sample)")
    gc = {
        g: [
            sum(c["counts"][i][j] for i, f in enumerate(c["files"]) if f["group"] == g)
            for j in range(len(ks))
        ]
        for g in c["groups"]
    }
    order = [c["reference"], *(g for g in c["groups"] if g != c["reference"])]
    for gi, g in enumerate(order):
        for j, k in enumerate(ks):
            lead = f"{g} · cluster {k}<br>{fmt(gc[g][j])} cells in 2 samples<br>mean "
            assert gbars[gi][j].startswith(lead)
    head, *rows = got["groups"]
    assert [t for t, _ in head][:4] == ["Cluster", "Group", "Cells", "Samples"]
    for row in rows:
        k, g = int(row[0][0][1:]), row[1][0]
        assert row[2][0] == fmt(gc[g][ks.index(k)])
    ref_g, other = c["reference"], order[1]
    for i in range(len(ks)):
        want = f"<br>{fmt(gc[other][i])} cells in {other}, {fmt(gc[ref_g][i])} in {ref_g}"
        assert all(t.endswith(want) for t in mheat[0][i])
