// Reports (docs/app/report.md): a 'Create report' button under the box plots tab's right column
// (slot 'cluster.more', drawn by cluster-panel/tab.js), and the run's report tab
// ('report:<rid>'): the builder of comparisons, then the run's reports with their PDFs.
import { el, docHead } from '../../shared/dom.js';
import { svg } from '../../shared/icons.js';
import { EV } from '../../shared/events.js';
import { S, emit, subscribe, idOf, activity, getPlot, reportsOf } from '../../shared/store.js';
import { registerView, registerSlot } from '../../shared/views.js';
import { renderBuilder, draftOf } from './builder.js';
import { renderList } from './list.js';
import { clusterVsRest } from './sides.js';

const keyOf = rid => `report:${rid}`;

// Opens the run's report tab; a first visit from cluster c starts with 'Cluster c vs the rest'.
function openFor(rid, c) {
  const draft = draftOf(S, rid);
  if (!draft.list.length && !draft.seeded && c != null) draft.list = [clusterVsRest(c)];
  draft.seeded = true;
  emit(EV.openTab, { key: keyOf(rid) });
  activity(`${rid}: reports${c != null ? ` (from cluster ${c})` : ''}`);
}

// The slot part: drawn after the box plots, in the right column's last row.
function more({ rid, cluster }) {
  const n = reportsOf(rid).length;
  return el('section', { class: 'cp-sec cp-more' },
    el('h4', { text: 'Report' }),
    el('div', { class: 'cp-more-row' },
      el('button', { type: 'button', class: 'btn', id: `cp-report-${rid}`, html: svg('report') + '<span>Create report</span>',
        title: `Compare clusters of run ${rid} in a PDF`, onclick: () => openFor(rid, cluster) }),
      n ? el('button', { type: 'button', class: 'linkbtn', text: `${n} report${n === 1 ? '' : 's'} of this run`, onclick: () => openFor(rid, null) }) : null),
    el('div', { class: 'note', text: 'A PDF of the box plots: pick the clusters to compare.' }));
}

function render(body, key) {
  const rid = idOf(key), draft = draftOf(S, rid);
  const live = el('div', { class: 'rp-live', 'aria-live': 'polite', role: 'status' });
  const doc = el('div', { class: 'doc rp-doc' },
    docHead(`Reports · ${rid}`, 'Each comparison is A, one or more clusters, against B: other clusters or the rest of the run. The PDF holds their cells, their markers\' box plots and the numbers, as the box plots tab shows them.'),
    live);
  body.append(doc);
  const builderHost = el('div', { class: 'rp-builder-host' }, el('div', { class: 'note', text: 'Loading the run…' }));
  doc.append(builderHost);
  const redrawList = renderList(doc, rid);
  let dead = false;
  getPlot(rid).then(P => {
    if (dead) return;
    builderHost.replaceChildren();
    renderBuilder(builderHost, { rid, P, draft, live, onCreated: () => redrawList() });
    // A redraw (a job ending reloads the workspace and redraws the tab) puts the focus back.
    const to = draft.focus && document.getElementById(draft.focus);
    if (to) to.focus({ preventScroll: true });
  }, e => { if (!dead) builderHost.replaceChildren(el('div', { class: 'callout', text: e.message })); });
  const off = subscribe(EV.jobsChange, ({ changed }) => { if (changed) redrawList(); });
  return () => {
    dead = true;
    off();
    const at = document.activeElement;
    draft.focus = at && body.contains(at) && at.id ? at.id : null;
  };
}

export function mount() {
  registerSlot('cluster.more', { render: more });
  registerView('report', {
    title: key => ({ name: `Reports ${idOf(key)}`, icon: 'report' }),
    crumbs: key => ['Runs', idOf(key), 'Reports'],
    render,
  });
}
