"""The box plots tab's Box / Violin switch ('cluster:<rid>', docs/app/cluster-panel.md), run in
Node on the public PBMC fixture r7 (cellkit.py), with each chart's Plotly draw recorded by its
host: Violin draws every row that has a box as a weighted violin, the density of that box's own
values and weights, with a bar Q1 to Q3 and a dot at the median that are the box's numbers,
while the label column, the hover points and the tables stay the boxes'; the choice is kept in
S.view, so closing the tab and opening it again keeps it. A row whose values are all equal has no
density and keeps its box. The tests skip where Node isn't installed."""

from __future__ import annotations

import math

import pytest

from cellkit import NODE, node_js

pytestmark = pytest.mark.skipif(NODE is None, reason="node isn't installed")
SHIFT = 0.19  # panel.js: a marker's cluster row sits SHIFT above its row, the rest's SHIFT below
NARROW = 0.32  # panel.js: the width of a pair's rows in the markers chart; 0.6 in the other

# open(): r7's box plots tab, once its sampled cells are in and the one-marker split is drawn;
# then { page, close }. chart(page, cls): the last draw of the chart in section cls. kinds(data):
# its traces sorted into boxes, violins, quartile bars, median dots and the hover points.
# densities(c): cluster c's densities per marker, the cluster's, the rest's and each group's, as
# stats.js finds them from the payloads the tab drew from and their cells' weights.
TAB = """
const { S, getPlot, getCells } = await import('./shared/store.js');
const stats = await import('./features/cluster-panel/stats.js');
const densities = async c => {
  const P = await getPlot('r7'), X = await getCells('r7'), w = stats.cellWeights(P, X);
  const of = (v, s) => stats.density(v.xs, v.ws, s);
  return P.columns.map((_, j) => {
    const b = stats.boxes(P, X, Float64Array.from(X.values, r => r[j]), c, w, true);
    return { all: of(b.allVals, b.all), rest: of(b.restVals, b.rest), parts: b.parts.map(p => of(p.vals, p.stats)) };
  });
};
(await import('./features/cluster-panel/index.js')).mount();
const drawn = new Map();
window.Plotly.react = (host, data, layout) => { drawn.set(host, { data, layout }); return Promise.resolve(); };
const click = n => (n.ls.click || []).forEach(f => f({ type: 'click', target: n, preventDefault() {} }));
const open = async () => {
  const body = new Fake('div');
  const close = views.viewFor('cluster').render(body, 'cluster:r7');
  const page = byClass(body, 'cp-page')[0];
  await settle(() => byClass(page, 'cp-one').length > 0);
  return { page, close };
};
const chart = (page, cls) => drawn.get(byClass(byClass(page, cls)[0], 'cp-chart')[0].kids[0]);
const kinds = data => ({
  boxes: data.filter(t => t.type === 'box'),
  violins: data.filter(t => t.fill === 'toself'),
  bars: data.filter(t => t.type === 'scatter' && t.mode === 'lines' && !t.fill),
  dots: data.filter(t => t.mode === 'markers' && t.marker.symbol === 'circle'),
  hover: data.filter(t => t.hovertemplate),
});
const button = (page, label) => byTag(page, 'button').find(b => b.textContent === label);
const notes = page => byClass(page, 'note').map(n => n.textContent);
"""


@pytest.fixture(scope="module")
def js(tmp_path_factory):
    return node_js(tmp_path_factory)


def rows_of(boxes: list[dict]) -> list[tuple[float, dict]]:
    """Each box's row and numbers, from the recorded box traces."""
    out = []
    for t in boxes:
        for i, y in enumerate(t["y"]):
            s = {k: t[k][i] for k in ("q1", "median", "q3", "lowerfence", "upperfence")}
            out.append((y, s))
    return sorted(out, key=lambda r: r[0])


def density_of(chart: str, y: float, dens: list[dict], marker: int) -> dict:
    """The density the violin at row y of chart is drawn from (dens: densities() in TAB). In the
    markers chart ('m') marker j's cluster sits SHIFT above row j and the rest's SHIFT below; the
    one-marker chart's ('o') rows run the cluster, each group, the rest, for marker."""
    if chart == "m":
        j = round(y)
        return dens[j]["all" if y < j else "rest"]
    return [dens[marker]["all"], *dens[marker]["parts"], dens[marker]["rest"]][round(y)]


def check_outline(t: dict, y: float, v: dict, half: float) -> None:
    """Violin trace t at row y is density v: its values out along the top edge and back along the
    bottom, closed at the smallest value, half wide either side of the row at its highest."""
    assert all(math.isfinite(e) for e in t["x"] + t["y"])
    at, d = v["at"], v["d"]
    top = max(d)
    assert t["x"] == at + at[::-1] + at[:1]
    edges = [y - half * e / top for e in d] + [y + half * e / top for e in d[::-1]]
    assert t["y"] == pytest.approx(edges + edges[:1], abs=1e-12)
    assert t["hoverinfo"] == "skip"


def by_row(traces: list[dict]) -> list[dict]:
    return sorted(traces, key=lambda t: sum(t["y"]) / len(t["y"]))


def check_violins(got: dict, want: list[tuple[float, dict]], of, half: float) -> None:
    """The violins of got (kinds()) sit one per row of want, the box chart's rows: each is its
    own row's density of(y) (check_outline), ends at or past its box's whiskers, and its bar and
    dot are the box's Q1, Q3 and median."""
    violins = by_row(got["violins"])
    assert len(violins) == len(want)
    for t, (y, s) in zip(violins, want, strict=True):
        check_outline(t, y, of(y), half)
        assert min(t["x"]) <= s["lowerfence"] and max(t["x"]) >= s["upperfence"]
    bars = sorted(
        (y, x0, x1)
        for t in got["bars"]
        for x0, x1, y in zip(t["x"][0::3], t["x"][1::3], t["y"][0::3], strict=True)
    )
    assert bars == [(y, s["q1"], s["q3"]) for y, s in want]
    (dots,) = got["dots"]
    assert sorted(zip(dots["y"], dots["x"], strict=True)) == [(y, s["median"]) for y, s in want]


def test_the_switch_draws_violins_with_the_boxes_numbers(js):
    """The tab opens on a state kept before the switch, which has no shape: boxes. Violin draws a
    violin for every row of both box charts; closing and opening the tab keeps it; Box goes back."""
    got = js(
        TAB + "S.view['cluster:r7'] = { cluster: 1, boxMarker: 0 };"
        " let { page, close } = await open();"
        " const box = { m: chart(page, 'cp-markers'), o: chart(page, 'cp-one'), notes: notes(page),"
        "   pressed: ['Box', 'Violin'].map(l => button(page, l).attrs['aria-pressed']),"
        "   group: byTag(page, 'div').find(d => d.attrs.role === 'group').attrs['aria-label'],"
        "   tables: byTag(page, 'table').map(t => t.textContent) };"
        " click(button(page, 'Violin'));"
        " const violin = { m: chart(page, 'cp-markers'), o: chart(page, 'cp-one'), notes: notes(page),"
        "   pressed: ['Box', 'Violin'].map(l => button(page, l).attrs['aria-pressed']),"
        "   tables: byTag(page, 'table').map(t => t.textContent) };"
        " close(); ({ page, close } = await open());"
        " const again = { shape: S.view['cluster:r7'].shape, m: kinds(chart(page, 'cp-markers').data).violins.length,"
        "   pressed: ['Box', 'Violin'].map(l => button(page, l).attrs['aria-pressed']) };"
        " click(button(page, 'Box')); const back = [S.view['cluster:r7'].shape, kinds(chart(page, 'cp-markers').data).violins.length];"
        " close();"
        " const k = d => ({ ...d, m: { kinds: kinds(d.m.data), layout: d.m.layout }, o: { kinds: kinds(d.o.data), layout: d.o.layout } });"
        " return { box: k(box), violin: k(violin), again, back, dens: await densities(1) };"
    )
    box, violin = got["box"], got["violin"]
    assert box["group"] == "Show as"
    assert box["pressed"] == ["true", "false"]  # a tab kept before the switch shows boxes
    assert violin["pressed"] == ["false", "true"]
    for c, half in (("m", NARROW / 2), ("o", 0.6 / 2)):
        b, v = box[c]["kinds"], violin[c]["kinds"]
        assert b["boxes"] and not b["violins"] and not b["bars"] and not b["dots"]
        assert not v["boxes"]  # every row has a density: no box is left
        want = rows_of(b["boxes"])
        check_violins(v, want, lambda y, c=c: density_of(c, y, got["dens"], 0), half)
        # the label column, the hover points and the chart's size are the boxes'
        assert v["hover"] == b["hover"]
        assert violin[c]["layout"]["annotations"] == box[c]["layout"]["annotations"]
        assert violin[c]["layout"]["height"] == box[c]["layout"]["height"]
    assert len(rows_of(box["m"]["kinds"]["boxes"])) == 64  # 32 markers, the cluster and the rest
    assert len(rows_of(box["o"]["kinds"]["boxes"])) == 4  # cluster 1, Demo A, Demo B, the rest
    assert violin["tables"] == box["tables"]
    said = (
        "Violins are weighted densities (Gaussian kernel, Silverman's bandwidth) trimmed to their"
        " values; the bar runs Q1 to Q3 and the dot is the median."
    )
    assert not any(said in n for n in box["notes"])
    assert sum(said in n for n in violin["notes"]) == 2  # under each box chart
    # the markers chart's note speaks of what is drawn: boxes with whiskers, or violins
    assert sum("whiskers reach" in n and "Beside each box" in n for n in box["notes"]) == 1
    box_says = (
        "Boxes are weighted quartiles; whiskers reach the last value within 1.5 IQR. Beside each"
        " box: its median [Q1, Q3]; hover a box for all its numbers. "
    )
    assert sum(box_says in n for n in box["notes"]) == 1
    assert not any("Beside each box" in n or "hover a box" in n for n in violin["notes"])
    assert (
        sum("in the hover reach" in n and "Beside each violin" in n for n in violin["notes"]) == 1
    )
    assert got["again"] == {"shape": "violin", "m": 64, "pressed": ["false", "true"]}
    assert got["back"] == ["box", 0]


def test_a_row_whose_values_are_all_equal_is_drawn_as_its_box(js):
    """r7's cells with marker 5 saturated in cluster 1, every one of its cells at the channel's
    largest value: that row has no spread and no density, so it keeps its box beside the
    violins, and nothing drawn is NaN."""
    got = js(
        TAB + "const read = globalThis.fetch;"
        " globalThis.fetch = async url => {"
        "   const r = await read(url);"
        "   if (!String(url).endsWith('GET__runs__r7__cells.json')) return r;"
        "   const X = await r.json(), top = Math.max(...X.values.map(v => v[5]));"
        "   X.values.forEach((v, i) => { if (X.cluster[i] === 1) v[5] = top; });"
        "   return { json: async () => X };"
        " };"
        " S.view['cluster:r7'] = { cluster: 1, boxMarker: 5, shape: 'violin' };"
        " const { page, close } = await open();"
        " const out = { m: kinds(chart(page, 'cp-markers').data), o: kinds(chart(page, 'cp-one').data), notes: notes(page) };"
        " const all = [...chart(page, 'cp-markers').data, ...chart(page, 'cp-one').data]"
        "   .flatMap(t => [...(t.x || []), ...(t.y || [])]).filter(v => v !== null);"
        " close();"
        " return { ...out, finite: all.every(Number.isFinite), dens: await densities(1) };"
    )
    assert got["finite"]
    m, o = got["m"], got["o"]
    # each violin is its own row's density, the rows those of the median dots
    for c, half in (("m", NARROW / 2), ("o", 0.6 / 2)):
        rows = sorted(got[c]["dots"][0]["y"])
        for t, y in zip(by_row(got[c]["violins"]), rows, strict=True):
            check_outline(t, y, density_of(c, y, got["dens"], 5), half)
    # the markers chart: marker 5's cluster row alone is a box; 63 violins
    assert [t["y"] for t in m["boxes"]] == [[5 - SHIFT]]
    assert m["boxes"][0]["q1"] == m["boxes"][0]["q3"] == m["boxes"][0]["median"]
    assert len(m["violins"]) == 63
    assert 5 - SHIFT not in m["dots"][0]["y"]
    # the one-marker chart on marker 5: the cluster and its groups are boxes, the rest a violin
    assert sorted(t["y"][0] for t in o["boxes"]) == [0, 1, 2]
    assert len(o["violins"]) == 1 and o["dots"][0]["y"] == [3]
    assert any("keep their box" in n for n in got["notes"])
