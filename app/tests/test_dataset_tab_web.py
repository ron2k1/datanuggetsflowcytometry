"""A dataset's tab, run in Node as test_datasets_page_web.py runs the page, with the dataset feature
real too. A click on a dataset's row in the explorer opens its tab and its folder, and the chevron
alone folds the folder. The tab lists every file of the dataset, ticked up to the files-per-gate
cap, with the gate form, which gates exactly the ticked files, and the gates its files are in. It
follows the workspace: a rename, a file added or deleted, a reload, and the dataset going, which
closes it. The workspace is test_datasets_page_web.py's: the recorded PBMC uploads (u3 to u6, in
gate g1) and x2 in Dataset 1, x1 in Dataset 2 and x3 in Dataset 3."""

from __future__ import annotations

import json

import pytest

from test_datasets_page_web import EXTRA, NODE, PBMC, REAL, P, build_page, mb
from test_datasets_web import variant

pytestmark = pytest.mark.skipif(NODE is None, reason="node isn't installed")

# The tab strip's names (Start is a stub here, so its tab shows its key), the crumbs, the doc's
# title and subtitle, its notes above the gate form, and the gate form's file box: its ticks, its
# count and its notes.
HELP = """
const tabs = () => $('#tabs').kids.map(t => t.kids[1].textContent);
const crumbs = () => $('#crumbs').kids.map(k => k.textContent).filter(Boolean);
const doc = () => $('#editor').find('doc');
const head = () => [doc().find('doc-title').textContent, doc().find('doc-sub').textContent];
const dsNotes = () => doc().findAll('ds-note').map(n => [n.className, n.textContent]);
const box = () => $('#editor').find('gate-files');
const checks = () => box().findAll('check').map(c => [c.textContent, c.kids[0].checked]);
const count = () => box().find('gate-files-head').kids[1].textContent;
const notes = () => box().findAll('note').filter(n => !n.hidden).map(n => n.textContent);
const capNotes = () => notes().filter(n => n.startsWith('A gate takes up to'));
const chev = name => item(name).find('tree-chev');
const open = async name => { item(name).find('tree-row').click(); await tick(); };
const shown = name => rows().some(r => r[1] === name);
const select = text => { box().findAll('linkbtn').find(b => b.textContent === text).click(); };
const tickBox = (i, on) => { const c = box().findAll('check')[i].kids[0]; c.checked = on; c.dispatch('change'); };
// "Add FCS files" on the open tab, then ups uploaded as the uploader hands them back: in the
// workspace, to the form's done, each in a tab behind this one, and a redraw.
const addFiles = async ups => {
  let done = null; const off = subscribe(EV.filesPick, p => { done = p && p.done; });
  box().find('gate-files-actions').kids[0].click(); off();
  S.localUploads.push(...ups); S.lastBatch = ups.map(u => u.id); done(ups);
  ups.forEach(u => emit(EV.openTab, { key: `upload:${u.id}`, background: true })); emit(EV.render); await tick();
};
"""
D1 = [*PBMC, EXTRA[1]]  # Dataset 1's files, in upload order
SPELLED = " One stain can be spelled two ways; check these name the same markers."
DIFFER = "FJComp-BV510-A: CD3 (190.fcs, 193.fcs, 199.fcs and 1 more) or CD3 BV510 (x2.fcs)"
OTHERS = "2 files in other datasets are not shown: a gate takes files from one dataset."
MORE = "Add more with the button or by dropping files on this box."


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    run = build_page(tmp_path_factory.mktemp("web"), (*REAL, "dataset"))
    return lambda body: run(HELP + body)


def label(u: dict) -> str:
    """u's line in the dataset tab's file box."""
    return f"{u['name']} · {u['rows']:,} events · {mb(u)}"


def ones(n: int, start: int = 1) -> list[dict]:
    """n more files of Dataset 1, a1.fcs on, as files read in the tab."""
    return [variant(PBMC[i % 4], f"a{i}") for i in range(start, start + n)]


def test_a_click_on_a_dataset_opens_its_tab_and_its_folder(page):
    """The row opens the dataset's tab, or shows it again, and opens its folder; it never folds
    it. The chevron, a button of its own, folds and unfolds the folder, says which it does, and
    keeps the focus; it opens no tab. The row is marked while its tab is shown, the tab is named
    after the dataset and the crumbs go through Datasets."""
    got = page(
        "const files = () => shown('190.fcs');"
        " chev('Dataset 1').click();"
        " const shut = [files(), chev('Dataset 1').attrs['aria-expanded'], chev('Dataset 1').attrs['aria-label'],"
        "   document.activeElement === chev('Dataset 1'), S.tabs.active];"
        " await open('Dataset 1');"
        " const opened = [files(), chev('Dataset 1').attrs['aria-expanded'], chev('Dataset 1').attrs['aria-label'],"
        "   S.tabs.active, item('Dataset 1').classList.contains('is-active'), tabs(), crumbs(), head()[0]];"
        " emit(EV.openTab, { key: 'start' }); await open('Dataset 1');"
        " const again = [files(), S.tabs.open, S.tabs.active];"
        " chev('Dataset 1').click();"
        " const folded = [files(), S.tabs.open, S.tabs.active, document.activeElement === chev('Dataset 1')];"
        " return [shut, opened, again, folded, [item('Dataset 1').find('tree-row').tag, chev('Dataset 1').tag]];"
    )
    shut, opened, again, folded, tags = got
    assert shut == [False, "false", "Expand Dataset 1", True, "start"]
    assert opened == [
        True, "true", "Collapse Dataset 1", "dataset:1", True, ["start", "Dataset 1"],
        ["Datasets", "Dataset 1"], "Dataset 1",
    ]  # fmt: skip
    assert again == [True, ["start", "dataset:1"], "dataset:1"]
    assert folded == [False, ["start", "dataset:1"], "dataset:1", True]
    assert tags == ["button", "button"]


def test_the_tab_lists_every_file_ticked_with_the_gate_form(page):
    """The tab names the dataset with its files, colour channels, events and size, warns where its
    files' stains differ and says what it lacks against the dataset with the most files. Its
    colour channels are listed with their stains. The gate form lists every file with its events
    and size, all ticked, and the gates already made from them as links."""
    got = page(
        "await open('Dataset 1');"
        " const chans = doc().findAll('ds-chan').map(c => c.textContent);"
        " const gated = doc().findAll('callout').filter(c => c.classList.contains('info')).map(c => c.textContent);"
        " const one = [head(), dsNotes(), checks(), count(), notes(), gated];"
        " doc().findAll('linkbtn').find(b => b.textContent === 'Open gate g1').click(); await tick();"
        " const toGate = S.tabs.active;"
        " await open('Dataset 2');"
        " return [one, chans, toGate, [head(), dsNotes(), checks(), count(),"
        "   doc().findAll('callout').filter(c => c.classList.contains('info')).length]];"
    )
    one, chans, to_gate, two = got
    x1 = EXTRA[0]
    events, size = sum(u["rows"] for u in D1), sum(u["bytes"] for u in D1)
    assert one == [
        ["Dataset 1", f"5 files · 32 colour channels · {events:,} events · {size / 1e6:.1f} MB"],
        [["note warn ds-note", f"Stains differ between this dataset's files: {DIFFER}.{SPELLED}"]],
        [[label(u), True] for u in D1],
        "5 of 5 selected, up to 8 per gate",
        [OTHERS, f"Stains differ between the ticked files: {DIFFER}.{SPELLED}", notes_more(one)],
        ["Already gated in g1. Open gate g1"],
    ]
    assert chans == [f"{c} {' or '.join(s)}".strip() for c, s in stains(D1).items()]
    assert "FJComp-BV510-A CD3 or CD3 BV510" in chans
    assert to_gate == "gate:g1"
    lacks = f"Compared with Dataset 1, the dataset with the most files, it lacks {P[0]}."
    assert two == [
        ["Dataset 2", f"1 file · 31 colour channels · {x1['rows']:,} events · {mb(x1)}"],
        [["note ds-note", lacks]],
        [[label(x1), True]],
        "1 of 1 selected, up to 8 per gate",
        0,
    ]


def stains(files: list[dict]) -> dict[str, list[str]]:
    """Each of the PBMC panel's colour channels with the stains files give it, trimmed, in the
    order the files first use them, each once."""
    out = {c: [] for c in P}
    for u in files:
        for c in u["columns"]:
            label = c["label"].strip()
            if c["name"] in out and label and label not in out[c["name"]]:
                out[c["name"]].append(label)
    return out


def notes_more(got) -> str:
    """The file box's last note, which goes on to say how to pick several files."""
    last = got[4][-1]
    assert last.startswith(MORE)
    return last


def test_the_cap_leaves_the_last_files_unticked_and_says_so(page):
    """A dataset with more files than a gate takes ticks the first ones, as many as it takes, and
    says the rest are left unticked."""
    extra = ones(5)
    got = page(
        f"S.localUploads.push(...{json.dumps(extra)}); emit(EV.render);"
        " await open('Dataset 1'); return [checks(), count(), notes()];"
    )
    files = [*D1, *extra]
    assert got[0] == [[label(u), i < 8] for i, u in enumerate(files)]
    assert got[1] == "8 of 10 selected, up to 8 per gate"
    assert got[2][:2] == [OTHERS, "A gate takes up to 8 files, so 2 of these 10 are left unticked."]


CAP_LEFT = "A gate takes up to 8 files, so {} of these {} {} left unticked."
CAP_OVER = "A gate takes up to 8 files, so untick {} of the {} ticked."


def test_the_cap_note_follows_the_ticks(page):
    """The note about the cap tells what is ticked now: how many the cap leaves unticked while as
    many are ticked as a gate takes, how many to untick when more are, and nothing when fewer are,
    whether by Select all, Select none, a tick by hand or a file joining the dataset."""
    got = page(
        f"S.localUploads.push(...{json.dumps(ones(5))}); emit(EV.render);"
        " await open('Dataset 1'); const at = () => [count(), capNotes()];"
        " const first = at(); select('Select all'); const all = at();"
        " emit(EV.render); await tick(); const redrawn = [...at(), checks().filter(c => c[1]).length];"
        " select('Select none'); const none = at();"
        " for (const i of [0, 1, 2, 3, 4, 5, 6, 7]) tickBox(i, true); const byHand = at();"
        " for (const i of [0, 1, 2]) tickBox(i, false); const fewer = at();"
        f" S.localUploads.push(...{json.dumps(ones(1, start=20))}); emit(EV.render); await tick();"
        " return [first, all, redrawn, none, byHand, fewer, at()];"
    )
    first, all_, redrawn, none, by_hand, fewer, joined = got
    assert first == ["8 of 10 selected, up to 8 per gate", [CAP_LEFT.format(2, 10, "are")]]
    assert all_ == ["10 of 10 selected, up to 8 per gate", [CAP_OVER.format(2, 10)]]
    assert redrawn == [*all_, 10]
    assert none == ["0 of 10 selected, up to 8 per gate", []]
    assert by_hand == first
    assert fewer == ["5 of 10 selected, up to 8 per gate", []]
    # The file that joins is ticked, as the cap leaves room, and still the cap leaves none out.
    assert joined == ["6 of 11 selected, up to 8 per gate", []]


def test_add_fcs_files_ticks_new_files_while_the_cap_leaves_room(page):
    """Add FCS files ticks the files it brings into the dataset while the cap leaves room, on the
    dataset's tab as on an upload's, so Find populations still gates what is ticked; the dataset's
    tab says how many the cap leaves unticked."""
    got = page(
        "const asked = []; api.startGate = async body => { asked.push(body);"
        "   return { job: { id: 'j99', kind: 'gate', status: 'queued', progress: 0, log_tail: [] }, gate_id: 'g99' }; };"
        f" S.localUploads.push(...{json.dumps(ones(2))}); emit(EV.render);"
        " await open('Dataset 1'); const before = [checks().map(c => c[1]), count()];"
        f" await addFiles({json.dumps(ones(2, start=3))});"
        " const after = [S.tabs.active, checks().map(c => c[1]), count(), capNotes()];"
        " $('#editor').findAll('primary').at(-1).click(); await tick();"
        " emit(EV.openTab, { key: 'upload:u3' }); await tick(); select('Select all'); const upload = [count()];"
        f" await addFiles({json.dumps(ones(2, start=5))});"
        " upload.push(S.tabs.active, checks().map(c => c[1]), count());"
        " return [before, after, asked.map(a => a.uploads), upload];"
    )
    before, after, asked, upload = got
    files = [*D1, *ones(4)]
    assert before == [[True] * 7, "7 of 7 selected, up to 8 per gate"]
    assert after == [
        "dataset:1", [*[True] * 8, False], "8 of 9 selected, up to 8 per gate",
        [CAP_LEFT.format(1, 9, "is")],
    ]  # fmt: skip
    assert asked == [[u["id"] for u in files[:8]]]
    # The upload's tab had all 9 ticked; neither new file is, and the form keeps its own count.
    assert upload == [
        "9 of 9 selected, up to 8 per gate", "upload:u3", [*[True] * 9, False, False],
        "9 of 11 selected, up to 8 per gate",
    ]  # fmt: skip


def test_find_populations_gates_exactly_the_ticked_files(page):
    """The tab's Find populations sends the ticked files, in the dataset's order, with the same
    settings the upload tab's form sends."""
    got = page(
        "const asked = []; api.startGate = async body => { asked.push(body);"
        "   return { job: { id: 'j99', kind: 'gate', status: 'queued', progress: 0, log_tail: [] }, gate_id: 'g99' }; };"
        " emit(EV.openTab, { key: 'upload:u3' }); await tick();"
        " $('#editor').findAll('primary').at(-1).click(); await tick();"
        " await open('Dataset 1');"
        " const x2 = box().findAll('check').find(c => c.textContent.startsWith('x2.fcs')).kids[0];"
        " x2.checked = false; x2.dispatch('change'); const counted = count();"
        " $('#editor').findAll('primary').at(-1).click(); await tick();"
        " return [asked, counted];"
    )
    asked, counted = got
    assert counted == "4 of 5 selected, up to 8 per gate"
    assert [a["uploads"] for a in asked] == [["u3"], ["u3", "u4", "u5", "u6"]]
    assert asked[1]["settings"] == asked[0]["settings"]


def test_the_tab_follows_the_workspace_and_closes_when_its_dataset_goes(page):
    """A rename shows at once in the tab's name, title and crumbs. A reload keeps the tab on its
    dataset. A file that joins the dataset is listed, ticked while the cap leaves room; a deleted
    one leaves the list. A dataset whose last file is deleted, or that a reload no longer has,
    closes its tab, and the next tab shows."""
    extra = ones(4)
    got = page(
        "api.deleteUpload = async () => ({});"
        " const { deleteUpload, loadWorkspace } = await import('./shared/store.js');"
        " await open('Dataset 2'); const two = S.tabs.active;"
        " item('Dataset 2').find('tree-act').click(); field().value = 'Less one'; press(field(), 'Enter'); await tick();"
        " const renamed = [S.tabs.active === two, tabs(), crumbs(), head()[0]];"
        " await open('Dataset 1'); const one = S.tabs.active;"
        " await loadWorkspace(); emit(EV.render); await tick();"
        " const reloaded = [S.tabs.open, S.tabs.active === one, head()[0], checks().length];"
        f" S.localUploads.push(...{json.dumps(extra)}); emit(EV.render); await tick();"
        " const added = [checks().map(c => c[1]), count()];"
        " await deleteUpload('u4'); emit(EV.render); await tick();"
        " const deleted = [checks().map(c => c[0].split(' ')[0]), count(), S.tabs.active === one];"
        " await open('Dataset 3'); const three = S.tabs.active;"
        " await deleteUpload('x3'); emit(EV.render); await tick();"
        " const closed = [S.tabs.open.includes(three), S.tabs.active === one, head()[0]];"
        " emit(EV.openTab, { key: two }); const get = api.workspace;"
        " api.workspace = async () => { const ws = await get();"
        "   return { ...ws, uploads: ws.uploads.filter(u => !['x1', 'x3', 'u4'].includes(u.id)) }; };"
        " await loadWorkspace(); emit(EV.render); await tick();"
        " return [renamed, reloaded, added, deleted, closed,"
        "   [S.tabs.open.includes(two), S.tabs.active === one, tabs(), head()[0]]];"
    )
    renamed, reloaded, added, deleted, closed, gone = got
    assert renamed == [True, ["start", "Less one"], ["Datasets", "Less one"], "Less one"]
    assert reloaded == [["start", "dataset:2", "dataset:1"], True, "Dataset 1", 5]
    assert added == [[*[True] * 8, False], "8 of 9 selected, up to 8 per gate"]
    after = [u["name"] for u in [*D1, *extra] if u["id"] != "u4"]
    assert deleted == [after, "7 of 8 selected, up to 8 per gate", True]
    assert closed == [False, True, "Dataset 1"]
    assert gone == [False, True, ["start", "Dataset 1"], "Dataset 1"]


def test_a_dataset_tab_whose_dataset_is_missing_says_so(page):
    """A dataset key the page does not know (none of its datasets has it) opens to a line saying
    so rather than a blank tab."""
    got = page(
        "emit(EV.openTab, { key: 'dataset:99' }); await tick();"
        " return [$('#editor').find('empty').textContent, tabs()];"
    )
    assert got == ["This dataset has no files.", ["start", "Dataset"]]
