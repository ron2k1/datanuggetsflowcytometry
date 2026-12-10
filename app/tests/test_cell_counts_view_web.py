"""Cell counts lead on the plot tab itself (features/plot/view.js and inspector.js), run in Node on
the public PBMC fixture r7 through the fixture transport (cellkit.py): the header counts the exact
cells of the clusters shown and follows a hidden cluster; the status bar gives the run's cells,
then its nuggets or sampled cells; the Points toggle calls the sampled cells Sampled, never Cells;
the Run section gives the run's cells beside its nuggets; and the size key names a nugget's
cells. Also the legend's CSS: its 280px-inspector rule by range, and the word "cells" hidden from
sight only. The tests skip where Node isn't installed."""

from __future__ import annotations

import re

import pytest

from cellkit import NBSP, NODE, WEB, fixture, fmt, node_js, ref, sampled

pytestmark = pytest.mark.skipif(NODE is None, reason="node isn't installed")
TOTAL = 107581

# The plot tab of r7, rendered into a stand-in body with a stand-in shell (its status line is a
# function the shell calls). Its first draw waits for the page, so the header is renderHead's.
VIEW = """
(await import('./features/plot/index.js')).mount();
const body = new Fake('div');
let status = null;
views.viewFor('plot').render(body, 'plot:r7', { setStatus: f => { status = f; }, refreshStatus() {}, setKeys() {} });
const head = () => (byClass(body, 'plot-count')[0] || { textContent: null }).textContent;
await settle(() => status && head());
const insp = () => byTag(body, 'aside').find(a => a.attrs['aria-label'] === 'Plot controls');
const seg = () => byTag(find(insp(), k => k.attrs['aria-label'] === 'Points')[0], 'button');
const points = () => seg().map(b => [b.textContent, b.attrs.title || null]);
const run = () => { const k = byClass(insp(), 'run-kv')[0].kids, out = [];
  for (let i = 0; i < k.length; i += 2) out.push([k[i].textContent, k[i + 1].textContent]); return out; };
const sizes = () => byClass(insp(), 'sk').map(s => s.attrs.title);
const seen = () => ({ head: head(), status: status(), points: points(), run: run(), sizes: sizes() });
"""


@pytest.fixture(scope="module")
def js(tmp_path_factory):
    return node_js(tmp_path_factory)


def shown(cells: float, pts: str) -> str:
    return f"{fmt(cells)}{NBSP}of 107,581{NBSP}cells shown ({pts.replace(' ', NBSP)}) · k{NBSP}={NBSP}8"


def test_the_plot_tab_leads_with_cells_and_never_calls_a_sample_cells(js):
    """Opened, then with cluster 3 hidden by its eye, then on the sampled cells: the header follows
    the clusters shown, the status bar stays on the run's cells, and the sampled cells are named
    as sampled wherever the tab counts them."""
    got = js(
        VIEW + "const out = [seen()];"
        " find(insp(), k => k.attrs['aria-label'] === 'Hide cluster 3')[0].ls.click[0]();"
        " await settle(() => head() !== out[0].head); out.push(seen());"
        " const was = head(); seg()[1].ls.click[0]();"
        " await settle(() => head() !== was); out.push(seen());"
        " return out;"
    )
    r, s = ref("r7"), sampled("r7")
    n = fixture("GET__runs__r7__cells.json")["n"]
    opened, hidden, cells = got
    assert opened["head"] == shown(TOTAL, "1,000 nuggets")
    assert opened["status"].startswith("107,581 cells · 1,000 nuggets · 2D · ")
    # the switch counts the sample before it is fetched, from the plot payload's sampled_cells
    assert fixture("GET__runs__r7__plot.json")["sampled_cells"] == n
    assert [t for t, _ in opened["points"]] == [
        "Nuggets (1,000)",
        f"Sampled cells ({fmt(n)}{NBSP}of{NBSP}107,581)",
    ]
    assert "the cell counts stay exact" in opened["points"][1][1]
    assert ["Cells", "107,581"] in opened["run"] and ["Nuggets", "1,000"] in opened["run"]
    assert ["Clusters", "k = 8"] in opened["run"]
    assert not any(k == "Sampled cells" for k, _ in opened["run"])
    assert opened["sizes"] and all(
        re.match(r"A nugget of [\d,]+ cells?: ", t) for t in opened["sizes"]
    )

    assert hidden["head"] == shown(TOTAL - r["cells"][3], f"{fmt(1000 - r['nuggets'][3])} nuggets")
    assert hidden["status"] == opened["status"]

    assert cells["head"] == shown(TOTAL - r["cells"][3], f"{fmt(n - s[3])} sampled")
    assert cells["status"].startswith(f"107,581 cells · {fmt(n)} sampled · 2D · ")
    # the switch names its sampled cells with the run's exact cells beside them, both labelled;
    # the brackets hold no breaking space, so a narrow button wraps before them (plot.css)
    assert [t for t, _ in cells["points"]] == [
        "Nuggets (1,000)",
        f"Sampled cells ({fmt(n)}{NBSP}of{NBSP}107,581)",
    ]
    assert ["Sampled cells", fmt(n)] in cells["run"] and ["Cells", "107,581"] in cells["run"]
    assert not any(t.startswith("Cells") for t, _ in cells["points"])


def test_a_plot_without_sampled_cells_keeps_the_plain_label(tmp_path_factory):
    """A server from before sampled_cells sends no count, so the switch says 'Sampled cells' until
    the sample is fetched, as it always did, then counts it. A root of its own, since the plot
    fixture is rewritten."""
    js = node_js(tmp_path_factory)
    strip = (
        "const fs = await import('node:fs');"
        " const u = new URL('./fixtures/GET__runs__r7__plot.json', import.meta.url);"
        " const j = JSON.parse(fs.readFileSync(u, 'utf8')); delete j.sampled_cells;"
        " fs.writeFileSync(u, JSON.stringify(j));"
    )
    got = js(
        strip + VIEW + "const out = [points()];"
        " const was = head(); seg()[1].ls.click[0]();"
        " await settle(() => head() !== was); out.push(points());"
        " return out;"
    )
    n = fixture("GET__runs__r7__cells.json")["n"]
    assert [t for t, _ in got[0]] == ["Nuggets (1,000)", "Sampled cells"]
    assert [t for t, _ in got[1]][1] == f"Sampled cells ({fmt(n)}{NBSP}of{NBSP}107,581)"


def test_the_legend_css_hides_the_word_from_sight_only_and_by_range():
    """The 280px inspector's rule (plot.css: max-width 1080px, one column from 760px down) is a
    range, so a fractional width never falls between the two layouts; the word "cells" there is
    hidden from sight but stays for screen readers (no display: none), and nowhere else: a list
    of millions keeps it (its rows shorten the number instead); a row's name keeps its full
    width."""
    css = (WEB / "features" / "legend" / "legend.css").read_text(encoding="utf-8")
    plot = (WEB / "features" / "plot" / "plot.css").read_text(encoding="utf-8")
    assert "@media (max-width: 1080px)" in plot and "@media (max-width: 760px)" in plot
    assert "@media (760px < width <= 1080px)" in css
    assert "min-width: 761px" not in css
    assert ".big" not in css
    rules = re.findall(r"([^{}]*\.cw[^{}]*)\{([^}]*)\}", css)
    assert len(rules) == 1
    for _, body in rules:
        assert "display" not in body and "clip-path: inset(50%)" in body
    assert re.search(
        r"\.lg \{[^}]*grid-template-columns: 12px minmax\(max-content, 1fr\) auto 22px", css
    )


def test_the_points_switch_wraps_rather_than_cut_its_count():
    """'Sampled cells (8,000 of 107,581)' is wider than half the 1440px inspector: the Points
    switch's buttons wrap, balanced, and grow, where every other switch keeps one line."""
    css = (WEB / "features" / "plot" / "plot.css").read_text(encoding="utf-8")
    js = (WEB / "features" / "plot" / "inspector.js").read_text(encoding="utf-8")
    assert "'seg full points'" in js
    rule = re.search(r"\.seg\.points button \{([^}]*)\}", css)
    assert rule, "no rule for the Points switch's buttons"
    body = rule.group(1)
    assert "white-space: normal" in body and "text-wrap: balance" in body
    assert "height: auto" in body
