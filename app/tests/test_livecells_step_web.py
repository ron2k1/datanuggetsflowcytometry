"""The Live cells step as drawn, app/web/features/live-cells/step.js, run in Node in the stand-in
DOM of test_clustering_web: what each row is named wherever it is named, the notes a row shows,
the note in place of the dropdowns when a file has no marker channel, the counts' line, and the
cluster form's note about the channel the step left out. The channel list is the PBMC demo's,
from the step's GET fixture; the histograms are the record fixture's. The modules are copied
beside a package.json that marks them as ES modules, so any Node from 18 on runs them; the tests
skip where Node isn't installed."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from test_clustering_web import GATE, PRELUDE, STATE
from test_livecells_web import SCATTER

WEB = Path(__file__).resolve().parents[1] / "web"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node isn't installed")

# What the step calls beyond test_clustering_web's stand-in DOM: a server that answers only
# through `answer` (never, by default), no element found by id, a theme with no colours and no
# resize observer. draw(channels, rows, o) renders the step and gives what the user reads and
# what assistive technology names. o may hold the suggestion, a record (the set's histograms)
# with lines, a counts answer with the filters it counted, `wait` ms to let the step talk to the
# server, and `go` to press Continue.
STEP = """
let answer = null;
stub('fetch', (url, init) => (answer ? Promise.resolve({ status: 200, ok: true, json: async () => answer(url, init) })
  : new Promise(() => {})));
stub('getComputedStyle', () => ({ getPropertyValue: () => '' }));
stub('ResizeObserver', class { observe() {} disconnect() {} });
document.getElementById = () => null;
window.removeEventListener = () => {};
const lc = await import('./features/live-cells/rows.js');
const { render } = await import('./features/live-cells/step.js');
const NOSUG = { viability: null, cd45: null, candidates: { viability: [], cd45: [] } };
const R = (role, channel, keep = role === 'viability' ? '<' : '>') => ({ role, channel, keep });
const draw = async (channels, rowsIn, o = {}) => {
  const ctx = { gid: 'g1', pops: [[1]], cofactor: null, steps: null, went: null,
    back() {}, skip() { ctx.went = 'skip'; }, done(x) { ctx.went = x; } };
  const st = ctx.state = { info: { gate_id: 'g1', channels, suggested: o.suggested || NOSUG, livecells: [] },
    infoErr: null, rows: rowsIn, reqKey: null, lid: null, jobId: null, record: null, loadErr: null, busy: false,
    retry: 0, wait: 0, posted: null, focus: null, lines: o.lines || {}, perFile: false, leaveOut: null, view: null,
    counts: { seq: 0, shown: null, sent: null, err: null, pending: false, timer: 0 } };
  if (o.record) {
    st.reqKey = JSON.stringify({ pops: ctx.pops, channels: lc.chosen(rowsIn), bins: config.LIVECELLS_BINS, cofactor: 'auto' });
    Object.assign(st, { lid: 'l1', record: o.record });
    if (o.counts) Object.assign(st.counts, { shown: o.counts, sent: o.sent });
  }
  const host = document.createElement('div');
  const off = render(host, ctx);
  if (o.wait) await new Promise(ok => setTimeout(ok, o.wait));
  const all = pred => find(host, pred);
  const aria = re => all(k => re.test(k.attrs['aria-label'] || '')).map(k => k.attrs['aria-label']);
  const out = {
    intro: all(k => k.className === 'doc-sub').map(words).join(''),
    labels: all(k => k.tag === 'label' && 'for' in k.attrs).map(words),
    selects: all(k => k.tag === 'select').map(s => ({ value: s.value, describedBy: s.attrs['aria-describedby'] || null,
      options: find(s, k => k.tag === 'option').map(x => x.value) })),
    notes: all(k => k.tag === 'small').map(k => [k.attrs.id || null, words(k)]),
    remove: aria(/^Remove (?!line on )/), removeLine: aria(/^Remove line on /),
    lineInputs: aria(/^Line on /), keeps: aria(/^Side of the line/),
    cards: all(k => k.className === 'lc-name').map(k => k.kids.map(words)),
    leave: all(k => /lc-leave/.test(k.className)).map(words),
    callouts: all(k => /callout/.test(k.className)).map(words),
    adds: all(k => k.className === 'lc-add').length,
    summary: all(k => k.className === 'sum').map(words).join(''),
    echo: all(k => k.className === 'lc-echo').map(words).join(''),
  };
  if (o.go) { all(k => k.className === 'btn primary')[0].on.click[0](); out.went = ctx.went; }
  if (off) off();
  return out;
};
"""


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    """page(body) runs body as an async function in Node with the stand-in DOM, STEP's draw, lc
    (rows.js) and config in scope, and returns what it returns, through JSON."""
    root = tmp_path_factory.mktemp("web")
    shutil.copytree(WEB / "shared", root / "shared")
    for name in ("live-cells", "population-picker"):
        shutil.copytree(WEB / "features" / name, root / "features" / name)
    (root / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    script = root / "run.js"

    def run(body: str):
        script.write_text(
            PRELUDE + STEP + f"const out = await (async () => {{ {body} }})();\n"
            "process.stdout.write(JSON.stringify(out === undefined ? null : out),"
            " () => process.exit(0));\n",
            encoding="utf-8",
        )
        done = subprocess.run(
            [NODE, str(script)], capture_output=True, text=True, timeout=60, check=False
        )
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)

    return run


@pytest.fixture(scope="module")
def step():
    """The step's GET fixture: the PBMC demo's file 1 channels and the package's suggestion."""
    path = WEB / "fixtures" / "GET__flow__gates__g1__livecells.json"
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def record():
    """The step's record fixture: histograms of the demo's dye and CD45 channels."""
    path = WEB / "fixtures" / "GET__flow__gates__g1__livecells__l1.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_a_file_of_scatter_and_time_shows_a_note_and_a_short_intro(page):
    """With nothing but scatter and Time there is no dropdown, no Add a channel and no histogram:
    a note says so, the intro doesn't describe controls that aren't there, and Continue goes on
    as Skip does."""
    only = [{"pnn": n, "pns": ""} for n in ("FSC-A", "FSC-H", "SSC-A", "SSC-H", "Time")]
    got = page(
        f"return draw({json.dumps(only)}, [R('viability', null), R('cd45', null)], {{ go: true }});"
    )
    assert got["selects"] == [] and got["labels"] == [] and got["adds"] == 0
    assert got["callouts"] == [
        (
            "There is no marker channel to filter on: every channel of the gate’s first file is"
            " forward or side scatter, or Time. Continue goes on to the cluster settings without"
            " live-cell filters, as Skip does."
        )
    ]
    assert got["intro"] and not re.search(r"dropdown|Add a channel|histogram|line", got["intro"])
    assert got["summary"] == "No live-cell filters" and got["went"] == "skip"


def test_the_step_names_each_row_after_its_marker(page, step, record):
    """On the demo, the CD45 row switched to the Alexa Fluor 647 channel reads IgG wherever the
    row is named: its dropdown's label, its card with the $PnN under it, its line input, keep
    switch and Remove line for assistive technology, and the step bar. The dropdowns list no
    scatter and no Time, and the dye's row names its channel in the Leave box."""
    rec = json.loads(json.dumps(record))
    rec["histograms"]["channels"][1]["channel"] = "FJComp-Alexa Fluor 647-A"
    rows = "[R('viability', 'FJComp-LIVE DEAD Blue-A'), R('cd45', 'FJComp-Alexa Fluor 647-A'), R(null, null)]"
    got = page(
        f"return draw({json.dumps(step['channels'])}, {rows}, {{ suggested: {json.dumps(step['suggested'])},"
        f" record: {json.dumps(rec)}, lines: {{ 'FJComp-LIVE DEAD Blue-A': 2397, 'FJComp-Alexa Fluor 647-A': 500 }},"
        " go: true });"
    )
    assert got["labels"] == ["DEAD", "IgG", "Channel 1"]
    assert got["remove"] == ["Remove Channel 1"]
    offered = got["selects"][1]["options"]
    assert offered[0] == "" and not set(offered) & {*SCATTER, "Time"} and len(offered) == 33
    assert got["cards"] == [
        ["DEAD", "FJComp-LIVE DEAD Blue-A"],
        ["IgG", "FJComp-Alexa Fluor 647-A"],
    ]
    assert got["lineInputs"] == ["Line on DEAD, raw value", "Line on IgG, raw value"]
    assert got["keeps"] == ["Side of the line to keep for DEAD", "Side of the line to keep for IgG"]
    assert got["removeLine"] == ["Remove line on DEAD", "Remove line on IgG"]
    assert got["leave"] == ["Leave DEAD out of the clustering"]
    assert got["summary"] == "DEAD < 2,397 · IgG > 500 · DEAD left out of the clustering"
    assert got["went"] == {
        "row_filters": [
            {"column": "FJComp-LIVE DEAD Blue-A", "op": "<", "value": 2397},
            {"column": "FJComp-Alexa Fluor 647-A", "op": ">", "value": 500},
        ],
        "exclude": "FJComp-LIVE DEAD Blue-A",
    }


def test_rows_on_the_page_never_share_a_name(page, step, record):
    """Two channels of one stain, CD3 on FITC-A and FITC-H, read in full in their rows, so the
    labels, Remove buttons, line inputs, keep switches and the step bar tell them apart; and the
    CD45 channel in an added row reads in full while the CD45 row is on None."""
    dup = [
        {"pnn": "FSC-A", "pns": ""},
        {"pnn": "FITC-A", "pns": "CD3"},
        {"pnn": "FITC-H", "pns": "CD3"},
    ]
    rec = json.loads(json.dumps(record))
    for h, pnn in zip(rec["histograms"]["channels"], ("FITC-A", "FITC-H")):
        h["channel"] = pnn
    rows = "[R('viability', null), R('cd45', null), R(null, 'FITC-A'), R(null, 'FITC-H')]"
    got = page(
        f"return draw({json.dumps(dup)}, {rows}, {{ record: {json.dumps(rec)},"
        " lines: { 'FITC-A': 2397, 'FITC-H': 15530 } });"
    )
    assert got["labels"] == ["Viability dye", "CD45", "CD3 (FITC-A)", "CD3 (FITC-H)"]
    assert got["remove"] == ["Remove CD3 (FITC-A)", "Remove CD3 (FITC-H)"]
    assert got["cards"] == [["CD3 (FITC-A)"], ["CD3 (FITC-H)"]]
    assert got["lineInputs"] == [
        "Line on CD3 (FITC-A), raw value",
        "Line on CD3 (FITC-H), raw value",
    ]
    assert got["keeps"] == [
        "Side of the line to keep for CD3 (FITC-A)",
        "Side of the line to keep for CD3 (FITC-H)",
    ]
    assert got["removeLine"] == ["Remove line on CD3 (FITC-A)", "Remove line on CD3 (FITC-H)"]
    assert got["summary"] == "CD3 (FITC-A) > 2,397 · CD3 (FITC-H) > 15,530"
    rows = "[R('viability', null), R('cd45', null), R(null, 'FJComp-PerCP-A')]"
    got = page(f"return draw({json.dumps(step['channels'])}, {rows});")
    assert got["labels"] == ["Viability dye", "CD45", "CD45 (FJComp-PerCP-A)"]
    assert got["remove"] == ["Remove CD45 (FJComp-PerCP-A)"]


def test_a_role_rows_note_follows_its_channel(page, step):
    """A role row's note about a missing suggestion shows only while the row is on None, so the
    CD45 row switched to IgG no longer says no channel looks like CD45. The viability row on a
    channel keeps a note that it is the dye's row, since its side and the Leave box go with the
    row whatever channel it holds; the dropdown is described by that note."""
    ch = json.dumps(step["channels"])
    got = page(f"return draw({ch}, [R('viability', null), R('cd45', 'FJComp-Alexa Fluor 647-A')]);")
    assert got["labels"] == ["Viability dye", "IgG"]
    assert [t for _, t in got["notes"]] == [
        "No channel's name looks like a viability dye. Choose one, or leave it on None."
    ]
    assert got["leave"] == []
    sug = json.dumps(step["suggested"])
    got = page(
        f"return draw({ch}, [R('viability', 'FJComp-BV510-A'), R('cd45', 'FJComp-PerCP-A')], {{ suggested: {sug} }});"
    )
    assert got["labels"] == ["CD3", "CD45"]
    ((note_id, text),) = got["notes"]
    assert text == (
        "The viability dye’s row: it starts on Keep below, and the box below leaves its channel"
        " out of the clustering."
    )
    assert [s["describedBy"] for s in got["selects"]] == [note_id, None] and note_id
    assert got["leave"] == ["Leave CD3 out of the clustering"]


def test_the_counts_name_the_rows_they_counted(page, step, record):
    """The counts answer the filters the step sent, 300 ms after the last line moved; its
    "Counted with" line names each by its row, as the step bar does, and keeps the package's echo,
    by $PnN, as the run gets them."""
    path = WEB / "fixtures" / "POST__flow__gates__g1__livecells__l1__counts.json"
    counts = path.read_text(encoding="utf-8")
    got = page(
        f"answer = url => (/\\/counts$/.test(url) ? {counts} : null);"
        f" return draw({json.dumps(step['channels'])},"
        " [R('viability', 'FJComp-LIVE DEAD Blue-A'), R('cd45', 'FJComp-PerCP-A')],"
        f" {{ suggested: {json.dumps(step['suggested'])}, record: {json.dumps(record)},"
        " lines: { 'FJComp-LIVE DEAD Blue-A': 2397, 'FJComp-PerCP-A': 15530 },"
        " wait: config.COUNTS_QUIET_MS + 200 });"
    )
    assert got["echo"] == (
        "Counted with DEAD < 2,397 and CD45 > 15,530"
        "As the run gets them: [FJComp-LIVE DEAD Blue-A] < 2397 and FJComp-PerCP-A > 15530"
    )


def test_the_cluster_form_names_the_channel_left_out(page):
    """The cluster form says which channel the Live cells step left out, by its marker and $PnN
    as its channel boxes do, and no longer calls it the viability dye, since the dye's row can
    hold any marker channel."""
    got = page(
        "const { clusterForm, renderCluster } = await import('./features/population-picker/cluster.js');"
        f" const g = {json.dumps(GATE)}; g.files[0].channels[2].pns = 'CD3'; {STATE}"
        " st.dye = 'B-A'; st.channels.delete('B-A');"
        " const doc = document.createElement('div');"
        " renderCluster(doc, { g, st, steps: null, back() {}, backLabel: 'Back', start: async () => {} });"
        " return find(doc, k => /note|pk-from/.test(k.className)).map(words).filter(w => /Live cells/.test(w));"
    )
    assert got == [
        "From Live cells: CD3 (B-A) left out of the channels.",
        (
            "CD3 (B-A) is unticked: the Live cells step left it out of the clustering. Tick it to"
            " cluster on it."
        ),
    ]
