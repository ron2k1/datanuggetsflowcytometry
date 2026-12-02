"""The cells table's tab (features/cell-rows, docs/app/cell-rows.md), run in Node (cellkit.py) on
real payloads: 202's recorded events uploaded twice, gated and clustered on a TestClient, as in
test_cell_rows.py, its answers handed to the live transport's fetch by URL (each URL the tab asks
for is fetched from the server, then the tab is run again with it). Checked: the head, the
columns and the rows against events_N.csv, the requests a sort, a file and a page make, the
empty, refused (413 and the rest) and fixture states, and the two ways in on the public PBMC
fixture r7: the point card's Show its cells and the box plots page's Cells of cluster C (N).
Also the Files tab's note on the tables that count from 0 (R2.4). The tests skip where Node
isn't installed."""

from __future__ import annotations

import json
from dataclasses import replace

import pandas as pd
import pytest

from cellkit import FEATURES, NODE, fmt, node_js, ref
from dnapp.core.config import CELLROWS_PAGE
from testkit import API, upload, wait_job

pytestmark = pytest.mark.skipif(NODE is None, reason="node isn't installed")
RUN = {"gate_id": "g1", "pops": [[1], [1, 2]], "cells_per_file": 300,
       "dn_num1": 1500, "dn_num2": 150, "k": 12, "tsne": True}  # fmt: skip
NAMES = {1: "202.fcs", 2: "202-2.fcs"}
EVENTS = 50000  # 202's events, in each upload
FROM0_EVENT = (
    "The event’s number in the file, from 1: event0 + 1. events_N.csv and cells.csv count event0 "
    "from 0."
)
FROM0_NUGGET = (
    "From 1: nugget0 + 1. nuggets_N.csv, events_N.csv and cells.csv count nugget0 from 0."
)
FIXTURE_TEXT = (
    "The cells table reads the run’s .fcs files on the server; fixture mode has none of them."
)


@pytest.fixture(scope="module")
def served(tmp_path_factory, fcs_202):
    from fastapi.testclient import TestClient

    from dnapp.main import create_app
    from testkit import make_settings

    settings = make_settings(tmp_path_factory.mktemp("cellrows-web"), "local")
    client = TestClient(create_app(settings), raise_server_exceptions=False)
    client.__enter__()
    for _ in range(2):
        assert upload(client, fcs_202).status_code == 201
    r = client.post(f"{API}/flow/gates", json={"uploads": ["u1", "u2"], "settings": {}})
    assert r.status_code == 202, r.text
    assert wait_job(client, r.json()["job"]["id"])["status"] == "done"
    r = client.post(f"{API}/flow/runs", json=RUN)
    assert r.status_code == 202, r.text
    assert wait_job(client, r.json()["job"]["id"])["status"] == "done"
    yield client, settings
    client.__exit__(None, None, None)


@pytest.fixture
def caps(served, monkeypatch):
    """caps(**over): the running server's caps with over, for this test only."""
    state = served[0].app.state.dn

    def set_caps(**over):
        caps = replace(state.settings.caps, **over)
        monkeypatch.setattr(state, "settings", replace(state.settings, caps=caps))

    return set_caps


@pytest.fixture(scope="module")
def js(tmp_path_factory):
    return node_js(tmp_path_factory, (*FEATURES, "report", "files"))


@pytest.fixture(scope="module")
def live_js(tmp_path_factory):
    """js with the live transport: shared/api picks it once, when PRELUDE first imports it."""
    return node_js(tmp_path_factory, FEATURES, search="")


def out(settings):
    return settings.data_dir / "ws" / "local" / "runs" / "r1"


def events(settings, n: int) -> pd.DataFrame:
    return pd.read_csv(out(settings) / f"events_{n}.csv")


def both(settings) -> tuple[int, dict[int, int]]:
    """The largest cluster with cells in both files, and its cells by file, from events_N.csv."""
    counts: dict[int, dict[int, int]] = {}
    for n in (1, 2):
        for c, k in events(settings, n).cluster.value_counts().items():
            counts.setdefault(int(c), {})[n] = int(k)
    c = max((c for c, k in counts.items() if len(k) == 2), key=lambda c: sum(counts[c].values()))
    return c, counts[c]


def cells(n: float) -> str:
    return f"{fmt(n)} {'cell' if n == 1 else 'cells'}"


def js_num(x: float) -> str:
    """A number as JavaScript writes it in a template: 150.0 as 150."""
    return str(int(x)) if float(x).is_integer() else repr(float(x))


# For live_js, whose transport is the live one: fetch over ROUTES, the server's answers by URL; a
# URL with none is recorded in `missing` and answered 404. The cell-rows feature mounted, the tabs
# it opens recorded, and the parts of its tab read back: show(key) renders a tab and waits for its
# first answer, step(f) does f and waits for the request it makes.
LIVE = """
const asked = [], missing = [];
stub('fetch', async url => {
  asked.push(url);
  if (!ROUTES[url]) missing.push(url);
  const r = ROUTES[url] || { status: 404, body: { error: { code: 'not_found', message: 'no route', param: null } } };
  return { ok: r.status < 400, status: r.status, json: async () => JSON.parse(JSON.stringify(r.body)) };
});
const { S, emit, subscribe } = await import('./shared/store.js');
const { EV } = await import('./shared/events.js');
(await import('./features/cell-rows/index.js')).mount();
const opened = [];
subscribe(EV.openTab, e => opened.push(e.key));
const click = n => (n.ls.click || []).forEach(f => f({ type: 'click', target: n, preventDefault() {} }));
const status = body => byClass(body, 'cr-status')[0];
const show = async key => {
  const body = new Fake('div'), n = asked.length;
  views.viewFor('cellrows').render(body, key);
  await settle(() => asked.length > n && status(body).textContent === '');
  await settle(() => false, 3);
  return body;
};
const step = async (body, f) => {
  const n = asked.length;
  f();
  await settle(() => asked.length > n && status(body).textContent === '');
  await settle(() => false, 3);
  return asked.at(-1);
};
const headOf = body => ({ title: byClass(body, 'doc-title')[0].textContent, sub: (byClass(body, 'doc-sub')[0] || { textContent: null }).textContent });
const heads = body => {
  const [groups, cols] = byClass(body, 'cr-table')[0].kids[0].kids;
  return { groups: groups.kids.map(th => [th.textContent, th.attrs.colspan]),
    cols: cols.kids.map(th => ({ text: th.textContent.replace(/[▲▼]/g, ''), title: th.attrs.title, sort: th.attrs['aria-sort'] ?? null })) };
};
const rowsOf = body => byClass(body, 'cr-table')[0].kids[1].kids.map(tr => ({ at: tr.className === 'cr-at',
  cells: tr.kids.map(td => td.textContent), tags: byClass(tr, 'cr-tag').map(t => [t.textContent, t.attrs.title]) }));
const sorter = (body, label) => byClass(body, 'cr-table')[0].kids[0].kids[1].kids.find(th => th.textContent.replace(/[▲▼]/g, '') === label).kids[0];
const pagerOf = body => { const [prev, next] = byTag(byClass(body, 'cr-pager')[0], 'button');
  return { range: byClass(body, 'cr-range')[0].textContent, prev: 'disabled' in prev.attrs, next: 'disabled' in next.attrs }; };
const download = body => { const d = byClass(byClass(body, 'doc-head')[0], 'btn')[0];
  return { tag: d.tag, href: d.attrs.href || null, download: d.attrs.download ?? null, disabled: 'disabled' in d.attrs, title: d.attrs.title }; };
const callout = body => { const c = byClass(body, 'callout')[0]; return c ? { cls: c.className, text: c.kids.length ? c.kids[0].textContent : c.textContent } : null; };
"""


def live(js, client, body: str, seed: dict | None = None) -> tuple[dict, dict]:
    """Runs body after LIVE and returns what it returns, with the server's answers by URL: each
    URL the tab asks for and ROUTES (seed, then the server's) lacks is fetched from the server,
    and the tab is run again until it asks for none it lacks. A pass that lacked one draws the
    404's refusal where body looks for the table, so its error stops that pass only."""
    routes: dict = dict(seed or {})
    for _ in range(8):
        got = js(
            f"const ROUTES = {json.dumps(routes)};"
            + LIVE
            + f"const res = await (async () => {{ {body} }})().catch(e => {{"
            " if (missing.length) return null; throw e; });"
            " return { res, missing, asked };"
        )
        if not got["missing"]:
            return got["res"], {"routes": routes, "asked": got["asked"]}
        for url in got["missing"]:
            r = client.get(url)
            routes[url] = {"status": r.status_code, "body": r.json()}
    raise AssertionError(f"the tab kept asking for new URLs: {got['missing']}")


def test_a_clusters_table_names_its_files_and_columns(live_js, served):
    """Head: the title and every file of the cluster with its exact cells. Columns: File, Upload,
    FCS event, SHA-256, Nugget, Cluster, Distance, the channels as flowio reads them, then the
    clustered arcsinh values, the heads that count from 1 saying so; rows sorted by file, then
    event, as events_N.csv holds them."""
    client, settings = served
    c, counts = both(settings)
    got, srv = live(
        live_js,
        client,
        f"const body = await show('cellrows:r1~c{c}');"
        " return { head: headOf(body), heads: heads(body), rows: rowsOf(body), dl: download(body),"
        "   files: byClass(body, 'cr-file').map(n => n.textContent), dist: byClass(body, 'cr-dist')[0].textContent };",
    )
    url = f"{API}/runs/r1/clusters/{c}/cells?sort=file&order=asc&offset=0"
    assert srv["asked"] == [url]
    p = srv["routes"][url]["body"]
    total = counts[1] + counts[2]
    assert got["head"] == {
        "title": f"Cells of cluster {c}",
        "sub": f"{fmt(total)} cells of run r1 in 2 files: 202.fcs ({fmt(counts[1])}), "
        f"202-2.fcs ({fmt(counts[2])})",
    }
    assert got["dist"] == p["distance"]["text"]
    chans = [x["label"] + (" *" if x["note"] else "") for x in p["channels"]]
    arcs = [x["label"] for x in p["arcsinh"]]
    assert (len(chans), len(arcs)) == (5, 3)
    assert got["heads"]["groups"] == [
        ["Cell", "7"],
        ["In the file, as flowio reads it", "5"],
        ["arcsinh(x / c), as clustered", "3"],
    ]
    cols = got["heads"]["cols"]
    assert [x["text"] for x in cols] == [
        "File", "Upload", "FCS event (from 1)", "SHA-256", "Nugget (from 1)", "Cluster",
        f"Distance ({p['distance']['unit']})", *chans, *arcs,
    ]  # fmt: skip
    assert (cols[2]["title"], cols[4]["title"]) == (FROM0_EVENT, FROM0_NUGGET)
    assert [x["sort"] for x in cols[:3]] == ["ascending", None, "none"]
    assert [x["title"] for x in cols[-3:]] == [f"c = {js_num(x['cofactor'])}" for x in p["arcsinh"]]
    # the rows: the cluster's cells by file, then event, as events_N.csv holds them
    want = sorted(
        (n, int(e)) for n in (1, 2) for e in events(settings, n).query(f"cluster == {c}").event0
    )
    rows = got["rows"]
    assert len(rows) == min(p["limit"], total) and p["matched"] == total
    for (n, e0), row, k in zip(want, rows, range(len(rows)), strict=False):
        assert (p["rows"]["file"][k], p["rows"]["event0"][k]) == (n, e0)
        assert row["cells"][:6] == [
            NAMES[n], f"u{n}", f"event {fmt(e0 + 1)} of {fmt(EVENTS)}", "matches",
            fmt(p["rows"]["nugget0"][k] + 1), str(c),
        ]  # fmt: skip
        assert len(row["cells"]) == 7 + 5 + 3
    assert got["files"][0].startswith("F1 202.fcs · upload u1")
    assert got["files"][0].endswith(f" · {cells(counts[1])} of {fmt(EVENTS)} events")
    assert got["files"][1].endswith(f" · {cells(counts[2])} of {fmt(EVENTS)} events")
    assert got["dl"] == {
        "tag": "a",
        "href": f"{API}/runs/r1/clusters/{c}/cells.csv",
        "download": "",
        "disabled": False,
        "title": f"{fmt(total)} cells, every column of the table, all its pages",
    }


def test_a_nuggets_table_opens_at_the_clicked_cell_with_its_center_tagged(live_js, served):
    """The point card's way in: EV.cellRows with the clicked cell's event0 opens the nugget's
    table at the page holding it, that row marked; the nugget's center (center method original)
    is tagged center, and only it, with a distance of 0. The nugget is the largest whose cells
    fit on one page, so its center is on the page the table opens at."""
    client, settings = served
    ev = events(settings, 1)
    sizes = ev.nugget0.value_counts()
    j = int(sizes[sizes <= CELLROWS_PAGE].idxmax())
    mine = ev[ev.nugget0 == j].sort_values("event0")
    e0 = int(mine.event0.iloc[len(mine) // 2])
    got, srv = live(
        live_js,
        client,
        f"emit(EV.cellRows, {{ rid: 'r1', file: 1, nugget0: {j}, event0: {e0} }});"
        " const key = opened.at(-1), at = JSON.parse(JSON.stringify(S.view[key]));"
        " const body = await show(key);"
        " return { key, at, head: headOf(body), rows: rowsOf(body), left: S.view[key].at };",
    )
    assert got["key"] == f"cellrows:r1~f1n{j}"
    assert got["at"] == {"file": None, "sort": "file", "order": "asc", "offset": 0,
                         "at": {"file": 1, "event0": e0}, "mark": {"file": 1, "event0": e0}}  # fmt: skip
    assert got["left"] is None  # once: a later sort or page asks for no cell
    url = f"{API}/runs/r1/nuggets/1/{j}/cells?sort=file&order=asc&offset=0&at={e0}"
    assert srv["asked"] == [url]
    p = srv["routes"][url]["body"]
    assert got["head"] == {
        "title": f"Cells of nugget {fmt(j + 1)}",
        "sub": f"{cells(len(mine))} of 202.fcs (upload u1), file 1 of run r1",
    }
    rows = got["rows"]
    marked = [k for k, r in enumerate(rows) if r["at"]]
    assert (
        marked == [p["at"]] and rows[p["at"]]["cells"][2] == f"event {fmt(e0 + 1)} of {fmt(EVENTS)}"
    )
    tagged = [k for k, r in enumerate(rows) if r["tags"]]
    assert tagged and tagged == [k for k, t in enumerate(p["rows"]["center"]) if t]
    for k in tagged:
        assert rows[k]["cells"][6] == "0center"
        tie = p["rows"]["center"][k]
        title = (
            f"{tie} cells sit at this center (duplicate events)"
            if tie > 1
            else "This cell is its nugget’s center"
        )
        assert rows[k]["tags"] == [["center", title]]


def test_a_sort_a_page_and_a_file_each_ask_for_their_rows(live_js, served):
    client, settings = served
    c, counts = both(settings)
    total = counts[1] + counts[2]
    got, srv = live(
        live_js,
        client,
        f"const body = await show('cellrows:r1~c{c}'); const out = {{ first: pagerOf(body) }};"
        " out.next = await step(body, () => click(byTag(byClass(body, 'cr-pager')[0], 'button')[1]));"
        " out.second = pagerOf(body);"
        " out.prev = await step(body, () => click(byTag(byClass(body, 'cr-pager')[0], 'button')[0]));"
        " out.asc = await step(body, () => click(sorter(body, 'FCS event (from 1)')));"
        " out.desc = await step(body, () => click(sorter(body, 'FCS event (from 1)')));"
        " out.sorted = heads(body).cols[2].sort;"
        " const pick = byClass(body, 'cr-files')[0];"
        " out.options = byTag(pick, 'option').map(o => o.textContent);"
        " out.file = await step(body, () => pick.ls.change[0]({ target: { value: '2' } }));"
        " out.filtered = { head: headOf(body), files: [...new Set(rowsOf(body).map(r => r.cells[0]))] };"
        " return out;",
    )
    base = f"{API}/runs/r1/clusters/{c}/cells"
    limit = srv["routes"][f"{base}?sort=file&order=asc&offset=0"]["body"]["limit"]
    assert total > limit, "the cluster's cells fill more than one page"
    assert got["first"] == {"range": f"1–{fmt(limit)} of {fmt(total)}", "prev": True, "next": False}
    assert got["next"] == f"{base}?sort=file&order=asc&offset={limit}"
    last = min(2 * limit, total)
    assert got["second"] == {
        "range": f"{fmt(limit + 1)}–{fmt(last)} of {fmt(total)}",
        "prev": False,
        "next": last >= total,
    }
    assert got["prev"] == f"{base}?sort=file&order=asc&offset=0"
    assert got["asc"] == f"{base}?sort=event&order=asc&offset=0"
    assert got["desc"] == f"{base}?sort=event&order=desc&offset=0"
    assert got["sorted"] == "descending"
    assert got["options"] == [
        f"All files ({fmt(total)})",
        f"202.fcs ({fmt(counts[1])})",
        f"202-2.fcs ({fmt(counts[2])})",
    ]
    assert got["file"] == f"{base}?file=2&sort=event&order=desc&offset=0"
    assert got["filtered"] == {
        "head": {
            "title": f"Cells of cluster {c}",
            "sub": f"{fmt(counts[2])} of its {fmt(total)} cells, in 202-2.fcs (upload u2)",
        },
        "files": ["202-2.fcs"],
    }


def test_the_empty_and_refused_states(live_js, served, caps):
    """A nugget that holds no cells; a refusal (the server's words, Try again asking again,
    Download off); and a cluster over the table's cap, whose file select comes from the plot's
    exact counts so a file can be picked. No nugget of a real run holds no cells (each holds at
    least the event it was built around, or its first-pass cells), so the empty table is the
    server's answer for nugget 1 of 202.fcs with its rows taken out, as scope_rows gives no file
    for a nugget with none."""
    client, settings = served
    c, counts = both(settings)
    url = f"{API}/runs/r1/nuggets/1/0/cells?sort=file&order=asc&offset=0"
    real = client.get(url).json()
    rows = {k: (None if v is None else []) for k, v in real["rows"].items()}
    empty = {**real, "total": 0, "matched": 0, "files": [], "at": None, "rows": rows}
    caps(cellrows_table_max=max(counts.values()))
    got, srv = live(
        live_js,
        client,
        "const none = await show('cellrows:r1~f1n0');"
        " const out = { none: { head: headOf(none), callout: callout(none), table: byClass(none, 'cr-table').length } };"
        f" const over = await show('cellrows:r1~c{c}');"
        " await settle(() => byClass(over, 'cr-files').length);"
        " const pick = byClass(over, 'cr-files')[0];"
        " out.over = { callout: callout(over), dl: download(over), options: byTag(pick, 'option').map(o => o.textContent) };"
        " out.again = await step(over, () => click(byTag(byClass(over, 'cr-retry')[0], 'button')[0]));"
        " await settle(() => byClass(over, 'cr-files').length);"
        " out.file = await step(over, () => byClass(over, 'cr-files')[0].ls.change[0]({ target: { value: '1' } }));"
        " out.picked = { head: headOf(over), rows: rowsOf(over).length, callout: callout(over) };"
        " return out;",
        seed={url: {"status": 200, "body": empty}},
    )
    words = "No cells: nugget 1 of file 1 of run r1 holds none."
    assert got["none"] == {
        "head": {"title": "Cells of nugget 1", "sub": words},
        "callout": {"cls": "callout info", "text": words},
        "table": 0,
    }
    base = f"{API}/runs/r1/clusters/{c}/cells"
    refused = srv["routes"][f"{base}?sort=file&order=asc&offset=0"]
    assert refused["status"] == 413
    over = got["over"]
    assert over["callout"] == {
        "cls": "callout cr-error",
        "text": refused["body"]["error"]["message"],
    }
    assert (over["dl"]["tag"], over["dl"]["disabled"]) == ("button", True)
    assert over["dl"]["title"] == "The table did not load"
    total = counts[1] + counts[2]
    assert ref_counts(served, c) == counts  # the plot's exact counts per file are events_N.csv's
    assert over["options"] == [
        f"All files ({fmt(total)})",
        f"202.fcs ({fmt(counts[1])})",
        f"202-2.fcs ({fmt(counts[2])})",
    ]
    assert got["again"] == f"{base}?sort=file&order=asc&offset=0"  # Try again asks again
    assert got["file"] == f"{base}?file=1&sort=file&order=asc&offset=0"
    limit = srv["routes"][got["file"]]["body"]["limit"]
    assert got["picked"] == {
        "head": {
            "title": f"Cells of cluster {c}",
            "sub": f"{fmt(counts[1])} of its {fmt(total)} cells, in 202.fcs (upload u1)",
        },
        "rows": min(counts[1], limit),
        "callout": None,
    }


def test_download_is_off_over_the_export_cap_saying_where_the_cells_are(live_js, served):
    """Over the server's export cap Download CSV is off, and its title says what to do: pick a
    file, or, for a table that is one file's already (a nugget's), that file's events_N.csv,
    which lists them. The server's answers, with the cap set under their cells."""
    client, settings = served
    c, _ = both(settings)
    seed, matched = {}, []
    for path in ("nuggets/1/0/cells", f"clusters/{c}/cells"):
        url = f"{API}/runs/r1/{path}?sort=file&order=asc&offset=0"
        body = client.get(url).json()
        matched.append(body["matched"])
        cap = {**body["limits"], "export_max": body["matched"] - 1}
        seed[url] = {"status": 200, "body": {**body, "limits": cap}}
    got, _ = live(
        live_js,
        client,
        "const n = await show('cellrows:r1~f1n0');"
        f" const c = await show('cellrows:r1~c{c}');"
        " return [download(n), download(c)];",
        seed=seed,
    )
    ends = ["the run’s events_1.csv lists them", "pick a file"]
    for dl, m, end in zip(got, matched, ends, strict=True):
        assert (dl["tag"], dl["disabled"], dl["href"]) == ("button", True, None)
        assert (
            dl["title"]
            == f"{fmt(m)} cells is more than the {fmt(m - 1)} this server exports at once; {end}"
        )


def ref_counts(served, c: int) -> dict[int, int]:
    """Cluster c's cells per file from the server's plot payload: the sum of its nuggets'
    weights, as cellTotals sums them."""
    client, _ = served
    n = client.get(f"{API}/runs/r1/plot").json()["nuggets"]
    per: dict[int, int] = {}
    for cl, w, f in zip(n["cluster"], n["weight"], n["file"], strict=True):
        if cl == c:
            per[f] = per.get(f, 0) + round(w)
    return per


def test_fixture_mode_asks_for_nothing(js):
    got = js(
        "const fetched = []; const real = globalThis.fetch;"
        " stub('fetch', async u => { fetched.push(String(u)); return real(u); });"
        " (await import('./features/cell-rows/index.js')).mount();"
        " const body = new Fake('div'); views.viewFor('cellrows').render(body, 'cellrows:r7~c3');"
        " await settle(() => false, 10);"
        " const c = byClass(body, 'callout')[0], d = byClass(byClass(body, 'doc-head')[0], 'btn')[0];"
        " return { callout: [c.className, c.textContent], fetched, tag: d.tag, disabled: 'disabled' in d.attrs, title: d.attrs.title,"
        "   head: byClass(body, 'doc-title')[0].textContent };"
    )
    assert got == {
        "callout": ["callout info", FIXTURE_TEXT],
        "fetched": [],
        "tag": "button",
        "disabled": True,
        "title": "The CSV comes from the server; fixture mode has none",
        "head": "Cells of cluster 3",
    }


# r7's plot tab in fixture mode with the cell-rows feature mounted, Plotly's handlers on the
# chart host recorded; take(src) clicks the 8th point drawn, then the card's Show its cells.
CARD = """
const { S, subscribe } = await import('./shared/store.js');
const { EV } = await import('./shared/events.js');
(await import('./features/cell-rows/index.js')).mount();
const opened = [];
subscribe(EV.openTab, e => opened.push(e.key));
const handlers = {};
Object.defineProperty(Fake.prototype, 'isConnected', { get() { return true; }, configurable: true });
Fake.prototype.on = function (type, f) { if (this.className === 'plot-div') handlers[type] = f; };
(await import('./features/plot/index.js')).mount();
const body = new Fake('div');
views.viewFor('plot').render(body, 'plot:r7', { setStatus() {}, refreshStatus() {}, setKeys() {} });
await settle(() => handlers.plotly_click);
const st = S.view['plot:r7'];
const take = async src => {
  await settle(() => st.src === src && handlers.plotly_click);
  await settle(() => false, 5);
  handlers.plotly_click({ points: [{ curveNumber: 1, pointNumber: 7 }] });
  await settle(() => st.point && st.point.src === src && byClass(body, 'pc-actions').length);
  const buttons = byTag(byClass(body, 'pc-actions')[0], 'button'), b = buttons.find(x => x.textContent.startsWith('Show its'));
  b.ls.click[0]({ type: 'click' });
  const key = opened.at(-1);
  return { i: st.point.i, names: buttons.map(x => x.textContent), text: b.textContent, key, view: JSON.parse(JSON.stringify(S.view[key])) };
};
"""


def test_the_point_cards_way_to_its_cells(js):
    """On a nugget the card offers Show its N cells, N the nugget's weight; on a sampled cell,
    Show its nugget's N cells, N that nugget's weight, found by file and nugget0. Each opens the
    nugget's table, a cell's at that cell. Box plots stays last."""
    got = js(
        CARD + "const nug = await take('nuggets');"
        " const Mn = makeModel(P7, null, 'nuggets');"
        " nug.want = { file: Mn.file[nug.i], nugget0: Mn.nugget[nug.i], weight: Mn.weight[nug.i] };"
        " const insp = byTag(body, 'aside').find(a => a.attrs['aria-label'] === 'Plot controls');"
        " byTag(find(insp, k => k.attrs['aria-label'] === 'Points')[0], 'button')[1].ls.click[0]();"
        " const cell = await take('cells');"
        " const Mc = makeModel(P7, X7, 'cells'), f = Mc.file[cell.i], n0 = Mc.nugget[cell.i];"
        " const j = P7.nuggets.nugget0.findIndex((n, k) => n === n0 && P7.nuggets.file[k] === f);"
        " cell.want = { file: f, nugget0: n0, event0: Mc.index[cell.i], weight: P7.nuggets.weight[j] };"
        " return { nug, cell };"
    )
    nug, cell = got["nug"], got["cell"]
    w = nug["want"]
    assert nug["text"] == f"Show its {cells(w['weight'])}"
    assert nug["names"][-2:] == [nug["text"], nug["names"][-1]]
    assert nug["names"][-1].startswith("Box plots of cluster ")
    assert nug["key"] == f"cellrows:r7~f{w['file']}n{w['nugget0']}"
    assert (nug["view"]["at"], nug["view"]["mark"], nug["view"]["offset"]) == (None, None, 0)
    w = cell["want"]
    assert cell["text"] == f"Show its nugget’s {cells(w['weight'])}"
    assert cell["key"] == f"cellrows:r7~f{w['file']}n{w['nugget0']}"
    at = {"file": w["file"], "event0": w["event0"]}
    assert (cell["view"]["at"], cell["view"]["mark"]) == (at, at)


def test_the_box_plots_page_offers_its_clusters_cells_before_create_report(js):
    """The slot's host holds the cells part, then the report's (features mount in main.js's
    order); the button names the cluster's exact cells and opens its table; a redraw keeps
    both, once each, in that order."""
    got = js(
        "const { S, emit, subscribe } = await import('./shared/store.js');"
        " const { EV } = await import('./shared/events.js');"
        " (await import('./features/cluster-panel/index.js')).mount();"
        " (await import('./features/cell-rows/index.js')).mount();"
        " (await import('./features/report/index.js')).mount();"
        " const opened = []; subscribe(EV.openTab, e => opened.push(e.key));"
        " S.view['cluster:r7'] = { cluster: 3, boxMarker: 0 };"
        " const body = new Fake('div'); views.viewFor('cluster').render(body, 'cluster:r7');"
        " const page = byClass(body, 'cp-page')[0];"
        " const button = () => byTag(byClass(page, 'cr-more')[0], 'button')[0];"
        " await settle(() => byClass(page, 'cp-one').length && button().textContent.includes('('));"
        " const seen = () => ({ last: page.kids.at(-1).className, slot: page.kids.at(-1).kids.map(k => k.className),"
        "   text: button().textContent, id: button().attrs.id, h: byTag(byClass(page, 'cr-more')[0], 'h4')[0].textContent });"
        " const first = seen(); button().ls.click[0]({ type: 'click' });"
        " emit(EV.themeChange, {}); await settle(() => button().textContent.includes('('));"
        " return { first, again: seen(), opened };"
    )
    want = {
        "last": "cp-slot",
        "slot": ["cp-sec cr-more", "cp-sec cp-more"],
        "text": f"Cells of cluster 3 ({fmt(ref('r7')['cells'][3])})",
        "id": "cp-cells-r7",
        "h": "Cells",
    }
    assert got["first"] == want
    assert got["again"] == want
    assert got["opened"] == ["cellrows:r7~c3"]


def test_the_files_tab_says_which_tables_count_from_0(js):
    """R2.4: under nuggets_N.csv, events_N.csv and cells.csv, what counts from 0; under no other
    file a note."""
    got = js(
        "(await import('./features/files/index.js')).mount();"
        " const body = new Fake('div'); views.viewFor('files').render(body, 'files:r7');"
        " await settle(() => byTag(body, 'tbody').length && byTag(body, 'tbody')[0].kids.length);"
        " return byTag(body, 'tbody')[0].kids.map(tr => [tr.kids[0].kids.filter(k => k.tag === '#text').map(k => k.textContent).join('').trim(),"
        "   (byClass(tr, 'fl-from0')[0] || { textContent: null }).textContent]);"
    )
    notes = dict(got)
    nug = "nugget0 counts from 0: the app’s Nugget 1 is nugget0 0. cluster counts from 1."
    ev = (
        "event0 and nugget0 count from 0: event0 0 is the file’s first event (FCS event 1). "
        "cluster counts from 1."
    )
    for n in (1, 2, 3, 4):
        assert notes.pop(f"nuggets_{n}.csv") == nug
        assert notes.pop(f"events_{n}.csv") == ev
    assert notes.pop("cells.csv") == (
        "event0 and nugget0 count from 0; file_number and cluster count from 1."
    )
    assert notes and all(v is None for v in notes.values())
