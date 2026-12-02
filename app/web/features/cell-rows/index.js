// Cells of a nugget or a cluster (docs/app/cell-rows.md): the tab 'cellrows:<rid>~c<cluster>' or
// 'cellrows:<rid>~f<file>n<nugget0>', every cell of its scope read back from the run's .fcs files
// on the server, a page at a time, with the whole table as a CSV. The point card opens it on a
// nugget (EV.cellRows, at the clicked cell), and a part of slot 'cluster.more' on a cluster.
import { el, docHead, fill } from '../../shared/dom.js';
import { svg } from '../../shared/icons.js';
import { EV } from '../../shared/events.js';
import { fmtInt } from '../../shared/format.js';
import { cellTotals, clusterOf } from '../../shared/cells.js';
import { S, emit, subscribe, idOf, activity, getPlot } from '../../shared/store.js';
import { registerView, registerSlot } from '../../shared/views.js';
import { api, FIXTURES } from '../../shared/api/index.js';
import { cellTable, headText, fileLines, fileSelect, pager, channelNotes } from './table.js';

export const keyOf = ({ rid, cluster, file, nugget0 }) => `cellrows:${rid}~${cluster != null ? `c${cluster}` : `f${file}n${nugget0}`}`;
// The table's cells from its key: {cluster} or {file, nugget0}; null for a key that names neither.
export function scopeOf(key) {
  const s = key.split('~')[1] || '';
  const c = /^c(\d+)$/.exec(s), n = /^f(\d+)n(\d+)$/.exec(s);
  return c ? { cluster: +c[1] } : n ? { file: +n[1], nugget0: +n[2] } : null;
}
// The tab's sort, filter and page, kept while it is open; `at`, the cell to open at, once.
const stateOf = key => S.view[key] || (S.view[key] = { file: null, sort: 'file', order: 'asc', offset: 0, at: null, mark: null });
const FIXTURE_TEXT = 'The cells table reads the run’s .fcs files on the server; fixture mode has none of them.';

function openOn({ rid, cluster, file, nugget0, event0 }) {
  const key = keyOf({ rid, cluster, file, nugget0 }), st = stateOf(key);
  st.offset = 0;
  st.at = event0 != null ? { file, event0 } : null;
  st.mark = st.at;
  emit(EV.openTab, { key });
  activity(cluster != null ? `${rid}: cells of cluster ${cluster}` : `${rid}: cells of nugget ${nugget0 + 1} of file ${file}`);
}

// The slot part: under the box plots' one-marker chart, before Create report.
function more({ rid, cluster: c }) {
  const btn = el('button', { type: 'button', class: 'btn', id: `cp-cells-${rid}`, title: `Every cell of cluster ${c} of run ${rid}, read back from its .fcs files`,
    text: `Cells of cluster ${c}`, onclick: () => openOn({ rid, cluster: c }) });
  getPlot(rid).then(P => { btn.textContent = `Cells of cluster ${c} (${fmtInt(clusterOf(cellTotals(P.nuggets), c).cells)})`; }, () => {});
  return el('section', { class: 'cp-sec cr-more' },
    el('h4', { text: 'Cells' }),
    btn,
    el('div', { class: 'note', text: 'Each cell’s file, event, nugget, distance to its nugget’s center and channel values, with a CSV.' }));
}

function render(body, key) {
  const rid = idOf(key), scope = scopeOf(key);
  if (!scope) { body.append(el('div', { class: 'doc' }, el('div', { class: 'callout', text: `${key} names no cells table.` }))); return undefined; }
  const st = stateOf(key);
  const head = el('div', { class: 'cr-head' }), files = el('div', { class: 'cr-meta' }), controls = el('div', { class: 'cr-controls' });
  const status = el('div', { class: 'cr-status', role: 'status', 'aria-live': 'polite' }), table = el('div', { class: 'cr-body' });
  body.append(el('div', { class: 'doc cr-doc' }, head, files, controls, status, table));
  let dead = false, seq = 0, last = null;

  // Download CSV: a link to the table's CSV, or a disabled button saying why there is none.
  function download(p, why) {
    const url = why ? null : api.cellRowsCsvUrl(rid, scope, { file: st.file });
    const reason = why || (url ? null : 'The CSV comes from the server; fixture mode has none');
    const inner = svg('download') + '<span>Download CSV</span>';
    return reason ? el('button', { type: 'button', class: 'btn', disabled: true, title: reason, html: inner })
      : el('a', { class: 'btn primary', href: url, download: true, title: `${fmtInt(p.matched)} cells, every column of the table, all its pages`, html: inner });
  }
  function drawHead(p, why) {
    const t = p ? headText(p) : { title: scope.cluster != null ? `Cells of cluster ${scope.cluster}` : `Cells of nugget ${fmtInt(scope.nugget0 + 1)}`, sub: null };
    fill(head, docHead(t.title, t.sub, download(p, why)), p ? el('div', { class: 'note cr-dist', text: p.distance.text }) : null);
  }
  // The controls: a cluster's file select (from the payload, or after a 413 from the plot's
  // exact counts per file) and the pager.
  function drawControls(p, choices) {
    const pick = choices && choices.length > 1 ? fileSelect(choices, p ? p.total : choices.reduce((a, f) => a + f.cells, 0), st.file, f => { st.file = f; st.offset = 0; load(); }) : null;
    fill(controls, pick, p ? pager(p, o => { st.offset = o; load(); }) : null);
  }
  function drawPage(p) {
    // Over the export cap: pick a file, or when the table is one file's already, its events_N.csv.
    const cap = p.limits.export_max, one = p.file != null ? p.file : scope.cluster == null ? scope.file : null;
    const why = cap != null && p.matched > cap ? `${fmtInt(p.matched)} cells is more than the ${fmtInt(cap)} this server exports at once; ${one == null ? 'pick a file' : `the run’s events_${one}.csv lists them`}` : null;
    drawHead(p, why);
    fill(files, ...fileLines(p));
    drawControls(p, scope.cluster != null ? p.files : null);
    if (!p.matched) {
      fill(table, el('div', { class: 'callout info', text: scope.cluster != null ? `No cells of cluster ${scope.cluster}${p.file != null ? ` in ${(p.files.find(f => f.number === p.file) || { name: `file ${p.file}` }).name}` : ''}.` : headText(p).sub }));
      return;
    }
    const scroll = el('div', { class: 'cr-scroll' }, cellTable(p, { mark: st.mark, onSort: (k, o) => { st.sort = k; st.order = o; st.offset = 0; load(); } }));
    fill(table, scroll, channelNotes(p));
    const at = scroll.querySelector && scroll.querySelector('tr.cr-at');
    if (at && at.scrollIntoView) at.scrollIntoView({ block: 'center' });
  }
  // A refusal: the server's words, Try again, and after a 413 the files to pick from.
  function drawError(e) {
    drawHead(last, 'The table did not load');
    const retry = el('button', { type: 'button', class: 'btn sm', text: 'Try again', onclick: () => load() });
    fill(table, el('div', { class: 'callout cr-error' }, el('div', { text: e.message }), el('div', { class: 'cr-retry' }, retry)));
    if (e.status === 413 && scope.cluster != null) {
      getPlot(rid).then(P => {
        if (dead) return;
        const per = cellTotals(P.nuggets).byClusterFile.get(scope.cluster) || new Map();
        drawControls(null, P.files.filter(f => per.get(f.number)).map(f => ({ number: f.number, name: f.name, cells: per.get(f.number) })));
      }, () => {});
    } else drawControls(null, null);
  }
  async function load() {
    const n = ++seq;
    status.textContent = 'Reading the cells from the .fcs files…';
    drawHead(last, 'The table is loading');
    const at = st.at;
    const q = { file: st.file, sort: st.sort, order: st.order, offset: st.offset,
      at: at ? at.event0 : null, at_file: at && scope.cluster != null ? at.file : null };
    try {
      const p = await api.cellRows(rid, scope, q);
      if (dead || n !== seq) return;
      st.at = null;
      st.offset = p.offset;
      last = p;
      status.textContent = '';
      drawPage(p);
    } catch (e) {
      if (dead || n !== seq) return;
      status.textContent = '';
      drawError(e);
    }
  }

  if (FIXTURES) {
    drawHead(null, 'The CSV comes from the server; fixture mode has none');
    fill(table, el('div', { class: 'callout info', text: FIXTURE_TEXT }));
  } else load();
  return () => { dead = true; };
}

export function mount() {
  registerSlot('cluster.more', { render: more });
  registerView('cellrows', {
    title: key => {
      const s = scopeOf(key);
      return { name: `Cells ${idOf(key)}`, hint: !s ? null : s.cluster != null ? `cluster ${s.cluster}` : `nugget ${s.nugget0 + 1} · F${s.file}`, icon: 'csv' };
    },
    crumbs: key => {
      const s = scopeOf(key);
      return ['Runs', idOf(key), 'Cells', !s ? '' : s.cluster != null ? `Cluster ${s.cluster}` : `Nugget ${s.nugget0 + 1} of file ${s.file}`];
    },
    render,
  });
  subscribe(EV.cellRows, openOn);
}
