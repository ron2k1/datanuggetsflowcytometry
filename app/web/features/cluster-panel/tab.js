// The box plots tab, 'cluster:<rid>' (docs/app/cluster-panel.md): one cluster of a run at the
// page's width, drawn by panel.js, with a Box / Violin switch and a cluster picker in its head.
// S.view[key] keeps the cluster, the marker split by group and the shape, so closing the tab and
// opening it again from the "+" menu comes back to them. The plot opens it on a cluster through
// EV.boxPlots.
import { el, docHead, seg } from '../../shared/dom.js';
import { plotUnits } from '../../shared/cofactor.js';
import { EV } from '../../shared/events.js';
import { S, emit, subscribe, idOf, activity, getPlot, getCells, getManifest } from '../../shared/store.js';
import { registerView, slotParts } from '../../shared/views.js';
import { renderPanel } from './panel.js';

const keyOf = rid => `cluster:${rid}`;
const stateOf = key => S.view[key] || (S.view[key] = { cluster: null, boxMarker: 0, shape: 'box' });
// How the box charts draw each row: its box, or its violin (panel.js). A state kept before the
// switch has no shape: boxes.
const SHAPES = [['box', 'Box'], ['violin', 'Violin']];

// EV.boxPlots: open the run's box plots on cluster c, or show them if the tab is open. The marker
// split by group stays, so one marker can be read cluster after cluster.
function openOn({ rid, cluster: c }) {
  const key = keyOf(rid), st = stateOf(key);
  st.cluster = c;
  emit(EV.openTab, { key });
  activity(`${rid}: box plots of cluster ${c}`);
}

function render(body, key) {
  const rid = idOf(key), st = stateOf(key);
  // The page sits in a size container: its two columns follow the editor's width, which the
  // explorer and the window share, not the window's.
  const page = el('div', { class: 'cp-page' });
  body.append(el('div', { class: 'cp-wrap' }, page));
  page.append(el('div', { class: 'doc muted', text: 'Loading the box plots…' }));
  let P = null, cells = null, cellsWhy = 'loading', off = null, dead = false;
  // A channel's sampled values, read once from the cells payload's rows.
  const cols = new Map();
  const column = j => {
    if (!cols.has(j)) cols.set(j, Float64Array.from(cells.values, r => r[j]));
    return cols.get(j);
  };

  // focus: the control to focus once drawn, 'pick' or 'shape', as the one used is drawn anew.
  function draw(focus = null) {
    if (dead) return;
    if (off) { off(); off = null; }
    const ks = P.clusters.map(x => x.cluster), colors = new Map(P.clusters.map(x => [x.cluster, x.color]));
    if (!ks.includes(st.cluster)) st.cluster = ks[0];
    const pick = el('select', { 'aria-label': 'Cluster', onchange: e => {
      st.cluster = +e.target.value;
      activity(`${rid}: box plots of cluster ${st.cluster}`);
      draw('pick');
    } }, ...ks.map(c => el('option', { value: String(c), selected: c === st.cluster, text: `Cluster ${c}` })));
    const shape = seg('Show as', SHAPES, st.shape === 'violin' ? 'violin' : 'box', v => { st.shape = v; draw('shape'); });
    const show = el('button', { type: 'button', class: 'btn sm', title: `Open the plot of ${rid} with cluster ${st.cluster} selected`,
      text: 'Show in the plot', onclick: () => emit(EV.clusterFocus, { rid, cluster: st.cluster }) });
    off = renderPanel(page, {
      P, st, cluster: st.cluster, color: c => colors.get(c), cells, cellsWhy, column,
      label: (j, short) => (short ? P.short_columns[j] : P.columns[j]),
      units: plotUnits(P, P.columns.map((_, j) => j)),
      tools: [el('div', { class: 'cp-tools' }, shape, pick, show)],
    }) || null;
    // Every part of slot 'cluster.more' in one host, in the order the features mount (the
    // report's last); after renderPanel, which replaces the page's children.
    const parts = slotParts('cluster.more').map(part => part.render({ rid, cluster: st.cluster }));
    if (parts.length) page.append(el('div', { class: 'cp-slot' }, ...parts));
    if (focus === 'pick') pick.focus({ preventScroll: true });
    if (focus === 'shape') shape.querySelector('button[aria-pressed="true"]')?.focus({ preventScroll: true });
  }

  Promise.all([getPlot(rid), getManifest(rid)]).then(([p, man]) => {
    if (dead) return;
    P = p;
    // A run made with cells_per_file = 0 sampled none: the counts still draw, the boxes can't.
    const none = !!(man.settings && man.settings.cells_per_file === 0);
    cellsWhy = none ? 'none' : 'loading';
    draw();
    if (none) return;
    getCells(rid).then(c => { cells = c; cellsWhy = null; draw(); }, e => { cellsWhy = e.message; draw(); });
  }, e => {
    if (!dead) body.replaceChildren(el('div', { class: 'doc' }, docHead(`Box plots · ${rid}`, null), el('div', { class: 'callout', text: e.message })));
  });

  // The charts' colours come from the theme: a switch redraws them.
  const offTheme = subscribe(EV.themeChange, () => { if (P) draw(); });
  return () => { dead = true; offTheme(); if (off) off(); };
}

export function registerBoxPlots() {
  registerView('cluster', {
    title: key => ({ name: `Box plots ${idOf(key)}`, icon: 'boxes' }),
    crumbs: key => ['Runs', idOf(key), 'Box plots'],
    render,
  });
  subscribe(EV.boxPlots, openOn);
}
