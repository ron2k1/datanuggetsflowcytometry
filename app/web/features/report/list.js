// A run's reports, newest first (docs/app/report.md): each one's title, date and comparisons, then
// by its job's status a progress bar with Cancel, the PDF to download, or why it ended. The status
// is read from the job the poll keeps fresh (S.ws.jobs), so a report moves on screen while the
// workspace still holds the record its POST answered; a done job reloads the workspace, which
// brings the PDF's pages and size.
import { el, fill, toast, confirmDanger } from '../../shared/dom.js';
import { svg } from '../../shared/icons.js';
import { fmtBytes, fmtDate, plural } from '../../shared/format.js';
import { api } from '../../shared/api/index.js';
import { EV } from '../../shared/events.js';
import { emit, activity, jobById, reportsOf, deleteReport } from '../../shared/store.js';
import { sideName, reportTitle } from './sides.js';

const SHOWN = 2;  // comparisons named in a row before 'and N more'
const ACTIVE = new Set(['queued', 'running']);
// Jobs whose Cancel was pressed: the worker stops at its next check, so the job runs on for a
// moment; its row says Cancelling… with Cancel off until the poll sees the job end.
const cancelling = new Set();

// The report's state: its job's where the poll has it, else the record's.
export function stateOf(p) {
  const j = jobById(p.job);
  return {
    status: j ? j.status : p.status,
    progress: j ? j.progress || 0 : p.progress || 0,
    error: (j && j.error) || p.error || null,
  };
}
// '3 comparisons: Cluster 3 vs the rest of the run, Clusters 2+4 vs Cluster 7, and 1 more'
export function comparisonsLine(list) {
  const named = list.slice(0, SHOWN).map(c => `${sideName(c.a)} vs ${sideName(c.b)}`);
  const more = list.length - named.length;
  return `${plural(list.length, 'comparison')}: ${named.join(', ')}${more ? `, and ${more} more` : ''}`;
}

function row(rid, p, redraw) {
  const { status, progress, error } = stateOf(p), busy = ACTIVE.has(status), id = `rp-${rid}-${p.id}`;
  // as its PDF is named; the id tells apart two untitled reports to a screen reader
  const name = reportTitle(rid, p.title), label = `${name} (${p.id})`;
  if (!busy) cancelling.delete(p.job);
  const del = el('button', {
    type: 'button', class: 'btn sm danger', id: `${id}-del`, 'aria-label': `Delete ${label}`,
    'aria-disabled': busy ? 'true' : null, 'aria-describedby': busy ? `${id}-why` : null,
    html: svg('trash') + '<span>Delete</span>',
    onclick: async () => {
      if (busy) return;
      const ok = await confirmDanger(`Delete ${label}?`, 'Its PDF is deleted too. The run stays as it is.', 'Delete',
        () => document.getElementById(`rp-${rid}-list`));
      if (!ok) return;
      try {
        await deleteReport(rid, p.id);
        activity(`${rid}: deleted report ${p.id}`);
        redraw();
      } catch (e) { toast(e.message, true); }
    },
  });
  let state;
  if (busy) {
    const pct = Math.round(progress * 100), stopping = cancelling.has(p.job);
    state = el('div', { class: 'rp-state' },
      el('div', { class: 'progress', role: 'progressbar', 'aria-label': `${label}: progress`, 'aria-valuemin': '0', 'aria-valuemax': '100', 'aria-valuenow': String(pct) },
        el('i', { style: `width:${pct}%` })),
      el('span', { class: 'rp-pct', id: `${id}-why`, text: stopping ? 'Cancelling…' : status === 'queued' ? 'Queued' : `Making the PDF · ${pct}%` }),
      el('button', { type: 'button', class: 'btn sm', id: `${id}-cancel`, 'aria-label': `Cancel ${label}`, text: 'Cancel',
        'aria-disabled': stopping ? 'true' : null, 'aria-describedby': stopping ? `${id}-why` : null,
        onclick: () => {
          if (cancelling.has(p.job)) return;
          cancelling.add(p.job);
          emit(EV.jobCancel, { id: p.job });
          redraw();
          const back = document.getElementById(`${id}-cancel`);
          if (back) back.focus();
        } }));
  } else if (status === 'done') {
    const url = api.reportUrl(rid, p.id);  // the server's link; null on a fixture page
    const facts = [p.pages != null ? plural(p.pages, 'page') : null, p.bytes != null ? fmtBytes(p.bytes) : null].filter(Boolean).join(' · ');
    state = el('div', { class: 'rp-state' },
      url ? el('a', { class: 'btn sm primary', href: url, download: `datanuggets-report-${rid}-${p.id}.pdf`, html: svg('download') + '<span>Download PDF</span>' })
        : el('span', { class: 'note', text: 'The PDF is on the server: a fixture page cannot fetch it.' }),
      facts ? el('span', { class: 'rp-facts', text: facts }) : null);
  } else {
    state = el('div', { class: 'rp-state' }, el('span', { class: 'note err', text: `${status === 'cancelled' ? 'Cancelled' : 'Failed'}${error ? `: ${error.message}` : '.'}` }));
  }
  return el('li', { class: 'rp-row', id },
    el('div', { class: 'rp-row-head' },
      el('span', { class: 'rp-row-icon', html: svg('report') }),
      el('div', { class: 'rp-row-text' },
        el('div', { class: 'rp-row-title', text: name }),
        el('div', { class: 'rp-row-sub', text: `${p.id} · ${fmtDate(p.created)} · ${comparisonsLine((p.request && p.request.comparisons) || [])}` })),
      del),
    state);
}

// Draws the run's reports into host; returns a redraw for the poll.
export function renderList(host, rid) {
  const list = el('ul', { class: 'rp-list', id: `rp-${rid}-list`, tabindex: '-1', 'aria-label': `Reports of run ${rid}` });
  const empty = el('div', { class: 'note', text: 'No reports yet. A report you create is listed here, with its PDF once it is made.' });
  function redraw() {
    const mine = reportsOf(rid).slice().reverse();
    empty.hidden = mine.length > 0;
    fill(list, mine.map(p => row(rid, p, redraw)));
  }
  host.append(el('section', { class: 'rp-reports' }, el('h3', { text: `Reports of run ${rid}` }), empty, list));
  redraw();
  return redraw;
}
