"""The kit of the cell-count tests (test_cell_counts_web.py, test_cell_counts_panels_web.py,
test_cell_counts_view_web.py): the web modules run in Node on the public PBMC fixtures r3 and r7
(four files each), drawn into a small stand-in for the DOM with Plotly's draws recorded, and the
references they are held to, summed in Python from the same payloads: a cluster's cells are the
sum of its nuggets' weights."""

from __future__ import annotations

import json
import shutil
import subprocess
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"
FIX = WEB / "fixtures"
NODE = shutil.which("node")
NBSP = " "
FEATURES = ("plot", "legend", "cluster-panel", "compare", "cell-rows")
FIXTURES = (
    "index.json",
    "GET__runs__r7.json",
    "GET__runs__r7__compare.json",
    "GET__runs__r7__plot.json",
    "GET__runs__r7__cells.json",
)

# Elements keep their children, attributes, listeners (ls) and text; Plotly.react and newPlot
# record each draw in `plotly` (newPlot leaves its layout as the host's _fullLayout), and a chart
# host's on() takes Plotly's events. Then the payloads P3, X3, P7 and
# X7 (plot and cells of r3 and r7), the modules, and helpers: find, byClass, byTag, legendState
# and rows, the legend's rows (name, count, its whole parts, whether it has the word), summary,
# list class and caption for a model and a state.
PRELUDE = """
import { readFileSync } from 'node:fs';
import { readFile } from 'node:fs/promises';
const stub = (k, v) => Object.defineProperty(globalThis, k, { value: v, configurable: true, writable: true });
class Fake {
  constructor(tag) {
    this.tag = tag; this.kids = []; this.attrs = {}; this.ls = {}; this.style = {};
    this.own = ''; this.innerHTML = ''; this.className = '';
    const cls = new Set();
    this.classList = { add: c => cls.add(c), remove: c => cls.delete(c), contains: c => cls.has(c),
      toggle: (c, on = !cls.has(c)) => (on ? cls.add(c) : cls.delete(c)) };
  }
  get nodeType() { return this.tag === '#text' ? 3 : 1; }
  get textContent() { return this.own + this.kids.map(k => k.textContent).join(''); }
  set textContent(v) { this.own = String(v); this.kids = []; }
  append(...ns) { this.kids.push(...ns.map(node)); }
  replaceChildren(...ns) { this.own = ''; this.kids = ns.map(node); }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(type, f) { (this.ls[type] ||= []).push(f); }
  querySelector() { return (this.inner ||= new Fake('span')); }
  querySelectorAll() { return []; }
  contains() { return false; }
  focus() {}
  remove() {}
  on() {}
}
const text = s => Object.assign(new Fake('#text'), { own: String(s) });
const node = n => (typeof n === 'string' ? text(n) : n);
stub('document', { querySelector: () => new Fake('q'), createElement: tag => new Fake(tag), createTextNode: text,
  addEventListener() {}, body: new Fake('body'), documentElement: new Fake('html'), activeElement: null });
stub('window', { innerWidth: 1440, addEventListener() {}, matchMedia: () => ({ matches: false }) });
stub('location', { search: '?fixtures=1' });
stub('localStorage', { getItem: () => null, setItem() {} });
stub('getComputedStyle', () => ({ getPropertyValue: () => '#888888' }));
stub('requestAnimationFrame', f => setTimeout(f, 0));
stub('ResizeObserver', class { observe() {} disconnect() {} });
stub('fetch', async url => {
  const t = await readFile(new URL(url, import.meta.url), 'utf8');
  return { json: async () => JSON.parse(t) };
});
const plotly = [];
window.Plotly = { react: (host, data, layout) => { plotly.push({ data, layout }); return Promise.resolve(); },
  newPlot: (host, data, layout) => { plotly.push({ data, layout }); host._fullLayout = layout; return Promise.resolve(); },
  purge() {}, Plots: { resize() { return Promise.resolve(); } }, Fx: { unhover() {} } };
const load = n => JSON.parse(readFileSync(new URL(`./data/${n}`, import.meta.url), 'utf8'));
const P3 = load('GET__runs__r3__plot.json'), X3 = load('GET__runs__r3__cells.json');
const P7 = load('GET__runs__r7__plot.json'), X7 = load('GET__runs__r7__cells.json');
const find = (n, pred, out = []) => { for (const k of n.kids) { if (pred(k)) out.push(k); find(k, pred, out); } return out; };
const byClass = (n, c) => find(n, k => (k.className || '').split(' ').includes(c));
const byTag = (n, t) => find(n, k => k.tag === t);
const settle = async (done, tries = 400) => { for (let i = 0; i < tries && !done(); i++) await new Promise(ok => setTimeout(ok, 5)); };
const cells = await import('./shared/cells.js');
const { makeModel } = await import('./features/plot/model.js');
const fig = await import('./features/plot/figure.js');
const views = await import('./shared/views.js');
(await import('./features/legend/index.js')).mount();
const legend = views.slotParts('plot.legend')[0];
const { renderPanel } = await import('./features/cluster-panel/panel.js');
const { pointCard } = await import('./features/plot/point-card.js');
const legendState = (o = {}) => ({ sel: new Set(o.sel || []), hidden: new Set(o.hidden || []), hover: o.hover ?? null,
  others: o.others || 'grey', search: '' });
const rows = (M, st) => {
  const lg = legend.render(M, st, () => {}, () => {});
  return { rows: byClass(lg.list, 'lg').map(r => {
      const [nm, cnt] = [byClass(r, 'nm')[0], byClass(r, 'cnt')[0]];
      return { name: nm.textContent, title: nm.attrs.title, cnt: cnt.textContent, cntTitle: cnt.attrs.title || null,
        parts: byClass(cnt, 'nw').map(n => n.textContent), word: byClass(cnt, 'cw').map(n => n.textContent) };
    }), sum: lg.sum.textContent, list: lg.list.className,
    cap: lg.cap ? { text: lg.cap.textContent, cls: lg.cap.className, hidden: lg.cap.attrs['aria-hidden'] || null } : null };
};
"""


def node_js(tmp_path_factory, features: tuple[str, ...] = FEATURES, search: str = "?fixtures=1"):
    """js(body): runs body as an async function in Node after PRELUDE and returns what it returns,
    through JSON. The web modules sit in a temporary root beside a package.json that marks them as
    ES modules, the fixtures Compare reads in fixtures/, and the payloads in data/; features names
    the feature folders copied, FEATURES and any a test adds. search is the page's location.search
    when PRELUDE first imports shared/api (through the store), which picks the transport once:
    fixtures by default, the live one with ''."""
    prelude = PRELUDE.replace(
        "stub('location', { search: '?fixtures=1' });",
        f"stub('location', {{ search: {json.dumps(search)} }});",
    )
    assert prelude != PRELUDE or search == "?fixtures=1"
    root = tmp_path_factory.mktemp("web")
    shutil.copytree(WEB / "shared", root / "shared")
    for name in features:
        shutil.copytree(WEB / "features" / name, root / "features" / name)
    (root / "fixtures").mkdir()
    for name in FIXTURES:
        shutil.copyfile(FIX / name, root / "fixtures" / name)
    (root / "data").mkdir()
    for run in ("r3", "r7"):
        for kind in ("plot", "cells"):
            name = f"GET__runs__{run}__{kind}.json"
            shutil.copyfile(FIX / name, root / "data" / name)
    (root / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    script = root / "run.js"

    def run(body: str):
        script.write_text(
            prelude + f"const out = await (async () => {{ {body} }})();\n"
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


def fixture(name: str) -> dict:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def fmt(n: float) -> str:
    return f"{round(n):,}"


def pct(a: float, b: float) -> str:
    """JS's (100 * a / b).toFixed(1): the exact double rounded half up, as toFixed rounds."""
    return f"{Decimal(100 * a / b).quantize(Decimal('0.1'), ROUND_HALF_UP)}%"


def ref(run: str) -> dict:
    """The run's cells per cluster (the sum of its nuggets' weights), nuggets per cluster, cells
    per cluster and file, and the total, from the plot payload."""
    n = fixture(f"GET__runs__{run}__plot.json")["nuggets"]
    cells: dict[int, float] = {}
    nuggets: dict[int, int] = {}
    per: dict[int, dict[int, float]] = {}
    for c, w, f in zip(n["cluster"], n["weight"], n["file"], strict=True):
        cells[c] = cells.get(c, 0) + w
        nuggets[c] = nuggets.get(c, 0) + 1
        per.setdefault(c, {})[f] = per.get(c, {}).get(f, 0) + w
    return {"cells": cells, "nuggets": nuggets, "per": per, "total": sum(n["weight"])}


def sampled(run: str) -> dict[int, int]:
    """The run's sampled cells per cluster, from the cells payload."""
    out: dict[int, int] = {}
    for c in fixture(f"GET__runs__{run}__cells.json")["cluster"]:
        out[c] = out.get(c, 0) + 1
    return out
