"""The report builder and the run's reports on a page, run in Node (docs/app/report.md): the real
features/report builder and list drawn into a small stand-in for the DOM, on the public PBMC run
r3's plot payload, in fixture mode. B as the rest of the run marks no cluster off, choosing
Clusters for B waits for a pick before it shows a fault, Each cluster vs the rest keeps the
comparisons built by hand, an untitled report is listed by its PDF's name, and Cancel shows it was
sent. The tab strip's + menu (on the page harness of test_datasets_page_web) opens a run's
reports. The modules are copied beside a package.json that marks them as ES modules, so any Node
from 18 on runs them; the tests skip where Node isn't installed."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

import test_datasets_page_web as harness

WEB = Path(__file__).resolve().parents[1] / "web"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node isn't installed")
page = harness.page  # the page harness, under the name pytest finds it by

# A stand-in for the DOM calls the builder and the list make: elements keep their parent,
# children, attributes, listeners, text and the checked, hidden and title properties; a click on a
# checkbox or radio flips it unless a listener prevents that, then sends change, as a browser's
# does; document.getElementById finds a connected element.
PRELUDE = """
import { readFileSync } from 'node:fs';
const stub = (k, v) => Object.defineProperty(globalThis, k, { value: v, configurable: true, writable: true });
class Fake {
  constructor(tag) {
    Object.assign(this, { tag, kids: [], attrs: {}, on: {}, style: {}, parent: null, own: '', innerHTML: '',
      className: '', value: '', checked: false, hidden: false, title: '' });
    const has = () => new Set(this.className.split(' ').filter(Boolean));
    const put = s => { this.className = [...s].join(' '); };
    this.classList = {
      add: c => { const s = has(); s.add(c); put(s); }, remove: c => { const s = has(); s.delete(c); put(s); },
      contains: c => has().has(c), toggle: (c, on = !has().has(c)) => { const s = has(); on ? s.add(c) : s.delete(c); put(s); return on; },
    };
  }
  get nodeType() { return this.tag === '#text' ? 3 : 1; }
  get firstChild() { return this.kids[0] || null; }
  get parentNode() { return this.parent; }
  get textContent() { return this.own + this.kids.map(k => k.textContent).join(''); }
  set textContent(v) { this.own = String(v); this.kids.forEach(k => { k.parent = null; }); this.kids = []; }
  adopt(n) { if (n.parent) n.remove(); n.parent = this; return n; }
  append(...ns) { this.kids.push(...ns.map(n => this.adopt(typeof n === 'string' ? text(n) : n))); }
  replaceChildren(...ns) { this.own = ''; this.kids.forEach(k => { k.parent = null; }); this.kids = []; this.append(...ns); }
  remove() { if (this.parent) { this.parent.kids.splice(this.parent.kids.indexOf(this), 1); this.parent = null; } }
  contains(n) { for (; n; n = n.parent) if (n === this) return true; return false; }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === 'checked' || k === 'hidden') this[k] = true; }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(type, f) { (this.on[type] ||= []).push(f); }
  dispatch(type) {
    const e = { type, target: this, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } };
    for (let n = this; n; n = n.parent) { e.currentTarget = n; (n.on[type] || []).forEach(f => f(e)); }
    return e;
  }
  click() {
    const box = this.tag === 'input' && ['checkbox', 'radio'].includes(this.attrs.type), was = this.checked;
    const group = this.attrs.type === 'radio' ? body.all().filter(n => n !== this && n.attrs.name === this.attrs.name && n.checked) : [];
    if (box) this.checked = this.attrs.type === 'radio' ? true : !was;
    group.forEach(n => { n.checked = false; });
    const e = this.dispatch('click');
    if (box && e.defaultPrevented) { this.checked = was; group.forEach(n => { n.checked = true; }); }
    else if (box && this.checked !== was) this.dispatch('change');
    return e;
  }
  focus() { document.activeElement = this; }
  all() { return this.kids.flatMap(k => [k, ...k.all()]); }
  findAll(cls) { return this.all().filter(k => k.classList.contains(cls)); }
  find(cls) { return this.findAll(cls)[0] || null; }
  querySelector() { return null; }
  querySelectorAll() { return []; }
}
const text = s => Object.assign(new Fake('#text'), { own: String(s) });
const body = new Fake('body'), toastBox = new Fake('div');
stub('document', {
  createElement: tag => new Fake(tag), createTextNode: text, body, activeElement: body, addEventListener() {},
  getElementById: id => body.all().find(n => n.attrs.id === id) || null,
  querySelector: s => (s === '#toast' ? toastBox : null),
});
stub('window', { innerWidth: 1440, addEventListener() {} });
stub('location', { search: '?fixtures=1' });
stub('localStorage', { getItem: () => null, setItem() {} });
const IN = JSON.parse(readFileSync(process.argv[2], 'utf8'));
const { S, subscribe } = await import('./shared/store.js');
const { EV } = await import('./shared/events.js');
const { renderBuilder, draftOf } = await import('./features/report/builder.js');
const { renderList } = await import('./features/report/list.js');
const byId = id => document.getElementById(id);
const live = new Fake('div');
// The builder of run r3 holding list, drawn anew, with a cap of cap comparisons.
function builder(list, cap = 24) {
  S.config = { limits: { report_comparisons_max: cap } };
  const draft = draftOf(S, 'r3');
  Object.assign(draft, { list, tried: false, error: null, busy: false });
  body.replaceChildren();
  const host = new Fake('div');
  body.append(host);
  renderBuilder(host, { rid: 'r3', P: IN.P, draft, live, onCreated() {} });
  return draft;
}
const titles = draft => draft.list.map(c => `${c.a.join('+')} vs ${c.b === 'rest' ? 'rest' : c.b.join('+')}`);
const offs = (i, side) => IN.P.clusters.map(c => c.cluster).filter(k => byId(`rp-r3-c${i}-${side}${k}`).parentNode.classList.contains('off'));
const card = i => ({ err: byId(`rp-r3-c${i}-err`).textContent, bad: byId(`rp-r3-c${i}`).classList.contains('bad') });
"""


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    """run(body) runs body as an async function after the prelude above, with IN.P r3's plot
    payload, and returns what it returns, through JSON."""
    root = tmp_path_factory.mktemp("web")
    shutil.copytree(WEB / "shared", root / "shared")
    shutil.copytree(WEB / "features" / "report", root / "features" / "report")
    (root / "fixtures").mkdir()
    shutil.copyfile(WEB / "fixtures" / "index.json", root / "fixtures" / "index.json")
    (root / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    plot = json.loads((WEB / "fixtures" / "GET__runs__r3__plot.json").read_text(encoding="utf-8"))
    data = root / "in.json"
    data.write_text(json.dumps({"P": plot}), encoding="utf-8")
    script = root / "run.js"

    def go(body: str):
        # The toast's timer would hold Node open for seconds, so the script exits once written.
        script.write_text(
            PRELUDE + f"const out = await (async () => {{ {body} }})();\n"
            "process.stdout.write(JSON.stringify(out === undefined ? null : out),"
            " () => process.exit(0));\n",
            encoding="utf-8",
        )
        done = subprocess.run(
            [NODE, str(script), str(data)], capture_output=True, text=True, timeout=60,
            check=False, encoding="utf-8",
        )  # fmt: skip
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)

    return go


def test_b_as_the_rest_marks_no_cluster_off(run):
    """With B the rest of the run, B's clusters are hidden and none is marked off, so B's note
    ('A cluster in A cannot be in B too.'), shown under a side with a cluster off, stays hidden.
    Once B is Clusters, A's cluster is off there, and only there."""
    got = run(
        "builder([{ a: [1], b: 'rest' }]);"
        " const rest = [offs(0, 'b'), offs(0, 'a'), byId('rp-r3-c0-b1').parentNode.parentNode.hidden];"
        " byId('rp-r3-c0-b-clusters').click();"
        " return [rest, [offs(0, 'b'), offs(0, 'a'), byId('rp-r3-c0-b1').parentNode.parentNode.hidden]];"
    )
    assert got == [[[], [], True], [[1], [], False]]


def test_choosing_clusters_for_b_waits_for_a_pick_before_a_fault(run):
    """Choosing Clusters for B leaves B empty for the user to fill: no fault shows until a B
    cluster is ticked and unticked again, or Create PDF is tried, and the line under B says no
    cluster is in B yet."""
    got = run(
        "const draft = builder([{ a: [1], b: 'rest' }]);"
        " byId('rp-r3-c0-b-clusters').click(); const picked = [card(0), byId('rp-r3-c0').textContent.includes('No cluster in B yet.')];"
        " byId('rp-r3-c0-b3').click(); const ticked = [card(0), titles(draft)];"
        " byId('rp-r3-c0-b3').click(); const emptied = card(0);"
        " byId('rp-r3-c0-b-rest').click(); byId('rp-r3-c0-b-clusters').click(); const again = card(0);"
        " byId('rp-r3-create').click(); const tried = card(0);"
        " return [picked, ticked, emptied, again, tried];"
    )
    fault = {"err": "Comparison 1: choose at least one cluster for B.", "bad": True}
    none = {"err": "", "bad": False}
    assert got == [[none, True], [none, ["1 vs 3"]], fault, none, fault]


def test_each_cluster_vs_the_rest_keeps_the_cards_built_by_hand(run):
    """Each cluster vs the rest adds one comparison per cluster against the rest, ahead of the
    comparisons built by hand, which stay; a blank card goes. Where that would pass the cap it is
    off and says why, and the list stays as it was."""
    got = run(
        "const draft = builder([{ a: [1], b: [3] }, { a: [3], b: 'rest' }, { a: [], b: 'rest' }]);"
        " const each = byId('rp-r3-each'); const before = [each.getAttribute('aria-disabled'), each.title];"
        " each.click(); const after = [titles(draft), live.textContent, each.getAttribute('aria-disabled'), each.title];"
        " const capped = builder([{ a: [1], b: [3] }, { a: [2, 4], b: [7] }], 9);"
        " const off = byId('rp-r3-each'); off.click();"
        " return [before, after, [titles(capped), off.getAttribute('aria-disabled'), off.title, live.textContent]];"
    )
    before, after, capped = got
    assert before == ["false", "Add a comparison of each cluster against the rest: 7 more"]
    assert after == [
        ["1 vs rest", "2 vs rest", "3 vs rest", "4 vs rest", "5 vs rest", "6 vs rest",
         "7 vs rest", "8 vs rest", "1 vs 3"],
        "Added 7 comparisons: each cluster against the rest of the run.",
        "true",
        "Each cluster against the rest is in the list already.",
    ]  # fmt: skip
    msg = "That makes 10 comparisons; a report holds at most 9 on this server."
    assert capped == [["1 vs 3", "2+4 vs 7"], "true", msg, msg]


def test_separately_names_the_comparisons_it_makes(run):
    """Separately, under A, makes one comparison per A cluster against the same B: the card's
    legend names them, numbered among all the comparisons (the next card's follow on), the lines
    under A and B count each cluster on its own, and Create PDF, Add comparison and Each cluster vs
    the rest count the comparisons made, not the cards. Grouped puts it back as one comparison."""
    got = run(
        "const sides = await import('./features/report/sides.js');"
        " const legend = i => byId(`rp-r3-c${i}`).find('rp-legend').textContent;"
        " const counts = i => byId(`rp-r3-c${i}`).findAll('rp-count').map(n => n.textContent);"
        " const draft = builder([{ a: [1, 2, 3], b: 'rest' }, { a: [4], b: [5] }], 4);"
        " const create = byId('rp-r3-create'), add = byId('rp-r3-add'), each = byId('rp-r3-each');"
        " const grouped = [legend(0), legend(1), create.title, add.getAttribute('aria-disabled'),"
        " byId('rp-r3-c0-a-grouped').checked, byId('rp-r3-c0-a-separately').checked];"
        " byId('rp-r3-c0-a-separately').click();"
        " const split = [legend(0), legend(1), draft.list[0].mode, create.title, counts(0), live.textContent,"
        " add.getAttribute('aria-disabled'), each.title];"
        " const own = [1, 2, 3].map(k => sides.sideLabel(IN.P, [k], [k])).join('; ');"
        " byId('rp-r3-c0-a-grouped').click();"
        " const back = [legend(0), legend(1), draft.list[0].mode, create.title];"
        " builder([{ a: [1, 2, 3], b: 'rest', mode: 'separately' }], 24); byId('rp-r3-each').click();"
        " const all = [titles(draftOf(S, 'r3')), byId('rp-r3-create').title];"
        " return [grouped, split, own, back, all];"
    )
    grouped, split, own, back, all_ = got
    assert grouped == [
        "Comparison 1: Clusters 1+2+3 vs the rest of the run", "Comparison 2: Cluster 4 vs Cluster 5",
        "Make a PDF of 2 comparisons", "false", True, False,
    ]  # fmt: skip
    title = "Comparisons 1 to 3: clusters 1, 2, 3, each vs the rest of the run"
    assert split[:4] == [title, "Comparison 4: Cluster 4 vs Cluster 5", "separately",
                         "Make a PDF of 4 comparisons"]  # fmt: skip
    assert split[4] == [own, "Rest of the run: every other cluster, for each."]
    assert own.startswith("Cluster 1: ") and "; Cluster 3: 17,484 cells, 16.3%" in own
    assert split[5] == title
    assert split[6:] == [
        "true",
        "That makes 9 comparisons; a report holds at most 4 on this server.",
    ]
    assert back == [
        "Comparison 1: Clusters 1+2+3 vs the rest of the run", "Comparison 2: Cluster 4 vs Cluster 5",
        "grouped", "Make a PDF of 2 comparisons",
    ]  # fmt: skip
    assert all_ == [
        ["4 vs rest", "5 vs rest", "6 vs rest", "7 vs rest", "8 vs rest", "1+2+3 vs rest"],
        "Make a PDF of 8 comparisons",
    ]


def test_a_new_card_starts_on_both_each_cluster_then_together(run):
    """A card Add comparison makes starts on Both: ticking clusters 1 and 3 makes three
    comparisons, 1 vs the rest, 3 vs the rest, then 1+3 vs the rest. The line under A counts each
    and then the pooled side, the line under B the rest against them together, and Create PDF
    counts three. Separately makes two of them and Grouped the pooled one."""
    got = run(
        "const sides = await import('./features/report/sides.js');"
        " const legend = i => byId(`rp-r3-c${i}`).find('rp-legend').textContent;"
        " const counts = i => byId(`rp-r3-c${i}`).findAll('rp-count').map(n => n.textContent);"
        " const draft = builder([]); byId('rp-r3-add').click();"
        " const fresh = ['grouped', 'separately', 'both'].map(m => byId(`rp-r3-c0-a-${m}`).checked);"
        " byId('rp-r3-c0-a1').click(); byId('rp-r3-c0-a3').click();"
        " const both = [legend(0), counts(0), byId('rp-r3-create').title,"
        " sides.requestOf('', draft.list).comparisons];"
        " const lines = [[1], [3], [1, 3]].map(s => sides.sideLabel(IN.P, s, s)).join('; ');"
        " const rest = sides.sideAmount(IN.P, 'rest', [1, 3]);"
        " byId('rp-r3-c0-a-separately').click();"
        " const sep = [legend(0), byId('rp-r3-create').title, live.textContent];"
        " byId('rp-r3-c0-a-grouped').click(); const grp = [legend(0), byId('rp-r3-create').title];"
        " return [fresh, both, lines, rest, sep, grp];"
    )
    fresh, both, lines, rest, sep, grp = got
    assert fresh == [False, False, True]
    title = "Comparisons 1 to 3: clusters 1, 3, each, then together, vs the rest of the run"
    assert both[0] == title
    assert both[1] == [
        lines,
        f"Rest of the run: every other cluster, for each; against them together, {rest}.",
    ]
    assert lines.startswith("Cluster 1: ") and "; Clusters 1+3: " in lines
    assert both[2:] == [
        "Make a PDF of 3 comparisons",
        [{"a": [1], "b": "rest"}, {"a": [3], "b": "rest"}, {"a": [1, 3], "b": "rest"}],
    ]  # fmt: skip
    sep_title = "Comparisons 1 to 2: clusters 1, 3, each vs the rest of the run"
    assert sep == [sep_title, "Make a PDF of 2 comparisons", sep_title]
    assert grp == [
        "Comparison 1: Clusters 1+3 vs the rest of the run",
        "Make a PDF of 1 comparison",
    ]


def test_a_repeat_an_edit_makes_on_an_untouched_card_shows_at_once(run):
    """Each cluster vs the rest gives one Both card per cluster. Ticking cluster 2 in card 1 makes
    it 1, 2, then 1+2 against the rest, so card 2 (cluster 2 against the rest), which nobody
    touched, now repeats comparison 2. The repeat shows on card 2 at once, so the marked card and
    'needs a fix' agree; unticking puts the list back with no fault."""
    got = run(
        "builder([]); byId('rp-r3-each').click();"
        " const fix = () => byId('rp-r3-fix').textContent;"
        " const before = [card(0), card(1), fix()];"
        " byId('rp-r3-c0-a2').click();"
        " const after = [card(0), card(1), fix(), byId('rp-r3-create').title];"
        " byId('rp-r3-c0-a2').click(); const back = [card(0), card(1), fix()];"
        " return [before, after, back];"
    )
    clean = {"err": "", "bad": False}
    before, after, back = got
    assert before == [clean, clean, ""]
    assert after == [
        clean, {"err": "Comparison 4 repeats an earlier one.", "bad": True},
        "1 comparison needs a fix", "Fix what is marked first.",
    ]  # fmt: skip
    assert back == [clean, clean, ""]


def test_a_mode_on_a_card_with_one_cluster_or_none_is_not_an_edit(run):
    """The mode radios come before A's boxes: picking one on a new card, or on a card of one
    cluster, changes nothing sent, so the card shows no fault yet; a mode picked with two
    clusters ticked is an edit."""
    got = run(
        "const draft = builder([]); byId('rp-r3-add').click();"
        " byId('rp-r3-c0-a-grouped').click(); const blank = [card(0), !!draft.list[0].edited];"
        " byId('rp-r3-c0-a3').click(); byId('rp-r3-c0-a3').click();"
        " const ticked = [card(0), !!draft.list[0].edited];"
        " builder([{ a: [1, 2], b: 'rest', mode: 'both' }]); byId('rp-r3-c0-a-separately').click();"
        " return [blank, ticked, !!draftOf(S, 'r3').list[0].edited];"
    )
    blank, ticked, two = got
    assert blank == [{"err": "", "bad": False}, False]
    # a tick is an edit: the empty A shows once the tick is undone
    assert ticked == [
        {"err": "Comparison 1: choose at least one cluster for A.", "bad": True},
        True,
    ]
    assert two is True


def test_a_tick_past_the_cap_shows_the_cap_fault_at_once(run):
    """A tick in a Separately card can take the list past the cap: the list's fault shows under
    Create PDF at once, as a card's fault does after an edit, and goes when the tick is undone.
    An empty list's fault still waits for Create PDF."""
    got = run(
        "builder([{ a: [1, 2, 3], b: 'rest' }, { a: [4], b: [5] }], 4);"
        " const now = () => [byId('rp-r3-whole').textContent, byId('rp-r3-create').title];"
        " byId('rp-r3-c0-a-separately').click(); const at = now();"
        " byId('rp-r3-c0-a6').click(); const over = [...now(), live.textContent];"
        " byId('rp-r3-c0-a6').click(); const back = now();"
        " builder([]); const empty = byId('rp-r3-whole').textContent;"
        " byId('rp-r3-create').click();"
        " return [at, over, back, [empty, byId('rp-r3-whole').textContent]];"
    )
    cap = "comparisons is 5; this server allows at most 4."
    at, over, back, empty = got
    assert at == ["", "Make a PDF of 4 comparisons"]
    assert over[:2] == [cap, "Fix what is marked first."]
    assert over[2].startswith("A: Cluster 1: ")  # the tick's own line is still said
    assert back == at
    assert empty == ["", "Add at least one comparison."]


def test_the_fix_line_counts_comparisons_not_cards(run):
    """'N comparisons need a fix' beside Create PDF counts the comparisons at fault, as the
    report holds them: both of a Separately card's comparisons repeat earlier ones, so it says 2
    while the card shows the first; with only one of them at fault it says 1."""
    got = run(
        "builder([{ a: [1], b: 'rest' }, { a: [2], b: 'rest' }, { a: [1, 2], b: 'rest', mode: 'separately' }]);"
        " const fix = () => byId('rp-r3-fix').textContent;"
        " byId('rp-r3-create').click(); const both = [fix(), card(2)];"
        " byId('rp-r3-c2-a-grouped').click(); const grouped = [fix(), card(2)];"
        " builder([{ a: [1], b: 'rest' }, { a: [1, 2], b: 'rest', mode: 'separately' }]);"
        " return [both, grouped, fix()];"
    )
    both, grouped, one = got
    assert both == [
        "2 comparisons need a fix",
        {"err": "Comparison 3 repeats an earlier one.", "bad": True},
    ]
    assert grouped == ["", {"err": "", "bad": False}]
    assert one == "1 comparison needs a fix"


REPORT = {
    "id": "p2", "run_id": "r3", "created": "2026-11-30T19:22:00Z", "job": "j9", "title": None,
    "request": {"comparisons": [{"a": [1], "b": "rest"}]}, "progress": 0.0, "pages": None,
    "bytes": None, "error": None, "url": None,
}  # fmt: skip
JOB = {"id": "j9", "kind": "report", "status": "running", "progress": 0.45, "stage": "draw",
       "message": None, "log_tail": [], "created": REPORT["created"], "started": REPORT["created"],
       "finished": None, "run_id": None, "gate_id": None, "error": None}  # fmt: skip


def test_an_untitled_report_is_listed_by_its_pdfs_name_and_a_cancel_shows_at_once(run):
    """An untitled report's row is named as its PDF is, 'Run r3: cluster report', as the builder
    says. Cancel sends the cancel once and the row says so at once, its Cancel off, until the job
    ends; then the row says it was cancelled."""
    got = run(
        f"S.ws.reports = [{json.dumps(REPORT | {'status': 'running'})}];"
        f" S.ws.jobs = [{json.dumps(JOB)}];"
        " const sent = []; subscribe(EV.jobCancel, e => sent.push(e.id));"
        " body.replaceChildren(); const host = new Fake('div'); body.append(host); const redraw = renderList(host, 'r3');"
        " const row = () => byId('rp-r3-p2'), cancel = () => row().findAll('btn').find(b => b.textContent === 'Cancel');"
        " const named = [row().find('rp-row-title').textContent, cancel().getAttribute('aria-label')];"
        " const first = row().find('rp-pct').textContent;"
        " cancel().click(); const asked = [row().find('rp-pct').textContent, cancel().getAttribute('aria-disabled')];"
        " cancel().click(); redraw(); const still = [row().find('rp-pct').textContent, sent];"
        " S.ws.jobs[0] = { ...S.ws.jobs[0], status: 'cancelled', error: { code: 'cancelled', message: 'The job was cancelled.' } };"
        " redraw();"
        " return [named, first, asked, still, row().find('rp-state').textContent];"
    )
    named, first, asked, still, ended = got
    assert named == ["Run r3: cluster report", "Cancel Run r3: cluster report (p2)"]
    assert first == "Making the PDF · 45%"
    assert asked == ["Cancelling…", "true"]
    assert still == ["Cancelling…", ["j9"]]
    assert ended == "Cancelled: The job was cancelled."


def test_the_tab_strips_plus_menu_opens_a_runs_reports(page):
    """The + menu lists, after each done run's box plots, its reports, which open its Reports tab
    (docs/app/report.md: Opening the builder)."""
    got = page(
        "$('#tab-add').click(); const m = document.body.find('menu');"
        " const items = m.findAll('mi').map(b => b.textContent);"
        " m.findAll('mi').find(b => b.textContent === 'Reports: r3').click();"
        " return [items, S.tabs.active];"
    )
    items, active = got
    runs = [i.split(": ")[1] for i in items if i.startswith("Box plots: ")]
    assert runs and [i for i in items if i.startswith("Reports: ")] == [
        f"Reports: {r}" for r in runs
    ]
    assert items.index(f"Reports: {runs[0]}") > items.index(f"Box plots: {runs[-1]}")
    assert active == "report:r3"
