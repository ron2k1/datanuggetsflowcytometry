"""Create report in the box plots tab, where the report feature meets the box plots' panel, run in
Node on the public PBMC fixture r7 (cellkit.py): the tab ('cluster:r7') draws the parts of slot
'cluster.more' in one host after the panel's sections, so the report's part is the host's last
child, once, after every redraw (the panel replaces the page's children); its Create report button opens the
run's Reports tab with the tab's cluster against the rest, seeded once; the link to the run's
reports shows only when the run has some and seeds nothing. cluster-panel.css puts the host in a
fourth row under the right column of the tab's two-column grid, and report.css no longer places
the part itself. The tests skip where Node isn't installed."""

from __future__ import annotations

import json
import re

import pytest

from cellkit import FEATURES, NODE, WEB, node_js

pytestmark = pytest.mark.skipif(NODE is None, reason="node isn't installed")
PANEL = ["cp-head", "cp-sec cp-counts", "cp-sec cp-markers", "cp-sec cp-one"]

# open(c, reports): r7's box plots tab on cluster c, with the workspace's reports, once its
# sampled cells are in and the one-marker split is drawn; then its page. clicks(n): the click
# listeners of n, called as a click would.
SLOT = """
const { S, emit, subscribe } = await import('./shared/store.js');
const { EV } = await import('./shared/events.js');
(await import('./features/cluster-panel/index.js')).mount();
(await import('./features/report/index.js')).mount();
const { draftOf } = await import('./features/report/builder.js');
const opened = [];
subscribe(EV.openTab, e => opened.push(e.key));
const classes = page => page.kids.map(k => k.className);
const click = n => (n.ls.click || []).forEach(f => f({ type: 'click', target: n, preventDefault() {} }));
const open = async (cluster, reports) => {
  S.ws.reports = reports;
  S.view['cluster:r7'] = { cluster, boxMarker: 0 };
  const body = new Fake('div');
  views.viewFor('cluster').render(body, 'cluster:r7');
  const page = byClass(body, 'cp-page')[0];
  await settle(() => byClass(page, 'cp-one').length > 0);
  return page;
};
"""


@pytest.fixture(scope="module")
def js(tmp_path_factory):
    return node_js(tmp_path_factory, (*FEATURES, "report"))


def test_create_report_is_the_box_plots_last_part_and_opens_the_builder_on_its_cluster(js):
    got = js(
        SLOT + "const page = await open(3, []);"
        " const drawn = classes(page), slot = classes(page.kids.at(-1));"
        " emit(EV.themeChange, {}); const redrawn = classes(page);"
        " const more = page.kids.at(-1).kids.at(-1), buttons = byTag(more, 'button');"
        " const part = { h: byTag(more, 'h4')[0].textContent, n: buttons.length, id: buttons[0].attrs.id,"
        "   html: buttons[0].innerHTML, title: buttons[0].attrs.title, note: byClass(more, 'note')[0].textContent };"
        " click(buttons[0]); const first = [[...opened], JSON.parse(JSON.stringify(draftOf(S, 'r7').list))];"
        " click(buttons[0]); const again = [[...opened], JSON.parse(JSON.stringify(draftOf(S, 'r7').list))];"
        " return { drawn, slot, redrawn, part, first, again };"
    )
    assert got["drawn"] == [*PANEL, "cp-slot"]
    assert got["slot"] == ["cp-sec cp-more"]  # the only part with the report alone
    assert got["redrawn"] == got["drawn"]  # a redraw puts the part back once, still last
    part = got["part"]
    assert (part["h"], part["n"], part["id"]) == ("Report", 1, "cp-report-r7")  # no reports yet
    assert part["html"].endswith("<span>Create report</span>")
    assert part["title"] == "Compare clusters of run r7 in a PDF"
    assert part["note"] == "A PDF of the box plots: pick the clusters to compare."
    assert got["first"] == [["report:r7"], [{"a": [3], "b": "rest", "mode": "both"}]]
    assert got["again"] == [
        ["report:r7", "report:r7"],
        [{"a": [3], "b": "rest", "mode": "both"}],
    ]  # seeded once


def test_the_link_to_a_runs_reports_opens_them_without_a_comparison(js):
    reports = [
        {"id": "p1", "run_id": "r7"},
        {"id": "p2", "run_id": "r7"},
        {"id": "p3", "run_id": "r3"},
    ]
    got = js(
        SLOT + f"const page = await open(5, {json.dumps(reports)});"
        " const buttons = byTag(page.kids.at(-1).kids.at(-1), 'button');"
        " click(buttons[1]); return [buttons.length, buttons[1].textContent, opened, draftOf(S, 'r7').list];"
    )
    assert got == [2, "2 reports of this run", ["report:r7"], []]


def test_cluster_panel_css_puts_the_slot_under_the_right_column():
    """From 960 px the tab is two columns: the markers' chart on the left, the counts over the
    one-marker split on the right. With the slot's host on the page, a fourth row under the split
    holds it, the markers' chart still spanning the left column. Below 960 px the page is one
    column and the host follows the split in the page's order. The slot's owner places the host;
    report.css no longer places its part, so a second part never takes the same grid area."""
    base = (WEB / "features" / "cluster-panel" / "cluster-panel.css").read_text(encoding="utf-8")
    css = (WEB / "features" / "report" / "report.css").read_text(encoding="utf-8")
    areas = r'grid-template-areas:\s*"head head"\s*"markers counts"\s*"markers one"'
    assert re.search(
        r"\.cp-page \{[^}]*grid-template-rows: auto auto 1fr;[^}]*" + areas + ";", base
    )
    wide = re.findall(r"@container \(min-width: 960px\) \{(.*?)\n\}", base, re.DOTALL)
    rule = [re.search(r"\.cp-page:has\(> \.cp-slot\) \{([^}]*)\}", w) for w in wide]
    rule = next(r for r in rule if r)
    assert "grid-template-rows: auto auto auto 1fr;" in rule.group(1)
    assert re.search(areas + r'\s*"markers slot";', rule.group(1))
    assert any(re.search(r"\.cp-page > \.cp-slot \{\s*grid-area: slot;\s*\}", w) for w in wide)
    assert "grid-area" not in css and ".cp-page" not in css
    html = (WEB / "index.html").read_text(encoding="utf-8")
    first = html.index('href="features/cluster-panel/cluster-panel.css"')
    assert first < html.index('href="features/report/report.css"')
    main = (WEB / "main.js").read_text(encoding="utf-8")
    assert re.search(r"const FEATURES = \[[^\]]*\bclusterPanel\b[^\]]*\breport\b", main)
