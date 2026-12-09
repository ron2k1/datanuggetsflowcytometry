// The cells table's parts (docs/app/cell-rows.md), drawn from one page of
// GET /runs/{rid}/clusters/{c}/cells or /runs/{rid}/nuggets/{f}/{n0}/cells and nothing else: no
// request here, so app/tests draws them in Node from a real payload.
import { el } from '../../shared/dom.js';
import { fmtInt, fmtNum, plural } from '../../shared/format.js';

// The heads that count from 1 where the run's tables count from 0 (docs/cli.md, Output files).
export const FROM0 = {
  event: 'The event’s number in the file, from 1: event0 + 1. events_N.csv and cells.csv count event0 from 0.',
  nugget: 'From 1: nugget0 + 1. nuggets_N.csv, events_N.csv and cells.csv count nugget0 from 0.',
};
// What the values under "In the file" are: flowio's read, as the run read them, which is not
// always the DATA segment's number (a channel's note says where it differs).
const READ = 'Each channel’s value as flowio reads it from the .fcs file, as the run read it: a channel stored on a log scale ($PnE) is decoded, a gain ($PnG) divided out, and a Time channel multiplied by $TIMESTEP. A channel marked * had its values changed so; its title says how. In a file stored as integers or 32-bit floats, a Time value shows as its stored value times $TIMESTEP worked in decimal where that is exact (1036 × 0.0001 shows 0.1036, where flowio gives 0.10360000000000001).';
const SHA = 12;  // hex digits of a file's SHA-256 the head shows; the CSV has all 64

const fileOf = (p, n) => p.files.find(f => f.number === n) || null;
const hour = s => {
  const d = new Date(s);
  return Number.isNaN(+d) ? s : d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
};

/**
 * The head's title and the line under it.
 * @param {object} p  a cells table payload
 * @returns {{ title: string, sub: string }}
 */
export function headText(p) {
  const s = p.scope, rid = p.run_id;
  if (s.kind === 'nugget') {
    const f = p.files[0];
    return { title: `Cells of nugget ${fmtInt(s.nugget)}`,
      sub: f ? `${plural(p.total, 'cell')} of ${f.name} (upload ${f.upload}), file ${f.number} of run ${rid}`
        : `No cells: nugget ${fmtInt(s.nugget)} of file ${s.file} of run ${rid} holds none.` };
  }
  const title = `Cells of cluster ${s.cluster}`;
  const f = p.file != null ? fileOf(p, p.file) : null;
  if (f) return { title, sub: `${fmtInt(p.matched)} of its ${plural(p.total, 'cell')}, in ${f.name} (upload ${f.upload})` };
  return { title, sub: `${plural(p.total, 'cell')} of run ${rid} in ${plural(p.files.length, 'file')}: ${p.files.map(x => `${x.name} (${fmtInt(x.cells)})`).join(', ')}` };
}

/**
 * One line per file of the page: its upload, its $FIL, the start of its SHA-256 (all of it in
 * the title and the CSV), its cells of the table's and its events, and the file's compensation
 * note, when it has a matrix.
 * @param {object} p
 */
export function fileLines(p) {
  return p.files.map(f => el('div', { class: 'cr-file' },
    el('span', { class: 'cr-fname', text: `F${f.number} ${f.name}` }),
    ` · upload ${f.upload}`,
    f.fil ? ` · $FIL ${f.fil}` : null,
    f.sha256 ? el('span', { title: `SHA-256 ${f.sha256}`, text: ` · SHA-256 ${f.sha256.slice(0, SHA)}…` }) : null,
    ` · ${plural(f.cells, 'cell')} of ${plural(f.n_events, 'event')}`,
    f.compensation ? el('div', { class: 'note cr-comp', text: f.compensation }) : null));
}

/**
 * The file select of a cluster's table: All files, then each file with its cells.
 * @param {{ number: number, name: string, cells: number }[]} files
 * @param {number} total
 * @param {number|null} current
 * @param {(file: number|null) => void} onFile
 */
export function fileSelect(files, total, current, onFile) {
  return el('select', { class: 'cr-files', 'aria-label': 'File', onchange: e => onFile(e.target.value === '' ? null : +e.target.value) },
    el('option', { value: '', selected: current == null, text: `All files (${fmtInt(total)})` }),
    ...files.map(f => el('option', { value: String(f.number), selected: f.number === current, text: `${f.name} (${fmtInt(f.cells)})` })));
}

/**
 * '1–500 of 6,204' with Previous and Next, each off at its end.
 * @param {object} p
 * @param {(offset: number) => void} onPage
 */
export function pager(p, onPage) {
  const from = p.matched ? p.offset + 1 : 0, to = Math.min(p.offset + p.limit, p.matched);
  return el('div', { class: 'cr-pager' },
    el('span', { class: 'cr-range', text: `${fmtInt(from)}–${fmtInt(to)} of ${fmtInt(p.matched)}` }),
    el('button', { type: 'button', class: 'btn sm', text: 'Previous', disabled: p.offset <= 0, onclick: () => onPage(Math.max(0, p.offset - p.limit)) }),
    el('button', { type: 'button', class: 'btn sm', text: 'Next', disabled: p.offset + p.limit >= p.matched, onclick: () => onPage(p.offset + p.limit) }));
}

// The SHA-256 cell: what the check of the file found, against which record, and when.
function checked(f) {
  const c = f && f.check;
  if (!c) return { text: '–', title: 'This page did not read the file' };
  const what = c.against === 'gates.json' ? 'the gate’s gates.json' : 'the run’s record (sources.json)';
  return { text: c.sha256 === 'match' ? 'matches' : c.sha256, title: `The file’s size and SHA-256 equal ${what} as of ${hour(c.at)}` };
}

/**
 * The page's rows under two head rows: the groups (the cell, the file's values, the clustered
 * values), then each column's sort button.
 * @param {object} p
 * @param {{ onSort: (key: string, order: 'asc'|'desc') => void, mark?: { file: number, event0: number }|null }} opt
 *   mark: the cell the table was opened at, its row marked on whichever page holds it
 */
export function cellTable(p, opt) {
  const R = p.rows, arcs = p.arcsinh, chans = p.channels, rid = p.run_id;
  const sorter = (label, key, title, cls = '') => {
    const on = p.sort === key, order = on && p.order === 'asc' ? 'desc' : 'asc';
    return el('th', { scope: 'col', class: cls, title, 'aria-sort': on ? (p.order === 'asc' ? 'ascending' : 'descending') : 'none' },
      el('button', { type: 'button', class: 'cr-sort', onclick: () => opt.onSort(key, on ? order : 'asc') },
        label, on ? el('span', { class: 's', 'aria-hidden': 'true', text: p.order === 'asc' ? '▲' : '▼' }) : null));
  };
  const plain = (label, title) => el('th', { scope: 'col', title, text: label });
  const heads = [
    sorter('File', 'file', 'The file the cell is in, by its number in the run'),
    plain('Upload', 'The upload the run read the file from'),
    sorter('FCS event (from 1)', 'event', FROM0.event, 'num'),
    plain('SHA-256', 'The check that the upload is still the file the run read'),
    sorter('Nugget (from 1)', 'nugget', FROM0.nugget, 'num'),
    sorter('Cluster', 'cluster', 'The cell’s cluster: its nugget’s', 'num'),
    sorter(`Distance (${p.distance.unit})`, 'distance', p.distance.text, 'num'),
    ...chans.map((c, j) => sorter(c.note ? `${c.label} *` : c.label, `fcs:${j}`, `$PnN ${c.pnn}${c.note ? `: ${c.note}` : ''}`, 'num cr-fcs')),
    ...arcs.map((a, k) => sorter(a.label, `arcsinh:${k}`, `c = ${a.cofactor}`, 'num cr-arc')),
  ];
  const groups = el('tr', { class: 'cr-groups' },
    el('th', { scope: 'colgroup', colspan: '7', text: 'Cell' }),
    el('th', { scope: 'colgroup', colspan: String(chans.length), class: 'cr-fcs', title: READ, text: 'In the file, as flowio reads it' }),
    arcs.length ? el('th', { scope: 'colgroup', colspan: String(arcs.length), class: 'cr-arc', text: 'arcsinh(x / c), as clustered' }) : null);
  const mark = opt.mark || null;
  const body = R.event0.map((e0, r) => {
    const f = fileOf(p, R.file[r]), chk = checked(f), tie = R.center ? R.center[r] : 0;
    const d = R.distance[r];
    return el('tr', { class: mark && mark.file === R.file[r] && mark.event0 === e0 ? 'cr-at' : null },
      el('th', { scope: 'row', class: 'cr-name', title: `file ${R.file[r]} of run ${rid}`, text: f ? f.name : `file ${R.file[r]}` }),
      el('td', { text: f ? f.upload : '' }),
      el('td', { class: 'num', text: `event ${fmtInt(e0 + 1)} of ${fmtInt(f ? f.n_events : null)}` }),
      el('td', { title: chk.title, text: chk.text }),
      el('td', { class: 'num', text: fmtInt(R.nugget0[r] + 1) }),
      el('td', { class: 'num', text: String(R.cluster[r]) }),
      el('td', { class: 'num', title: d == null ? null : String(d) }, fmtNum(d),
        tie ? el('span', { class: 'cr-tag', title: tie > 1 ? `${tie} cells sit at this center (duplicate events)` : 'This cell is its nugget’s center', text: 'center' }) : null),
      ...R.fcs[r].map(v => el('td', { class: 'num cr-fcs', text: v == null ? '' : String(v) })),
      ...R.arcsinh[r].map(v => el('td', { class: 'num cr-arc', title: v == null ? null : String(v), text: v == null ? '' : fmtNum(v) })));
  });
  return el('table', { class: 'cr-table' }, el('thead', null, groups, el('tr', null, ...heads)), el('tbody', null, ...body));
}

// The channels whose values flowio's read changed, under the table: what it did to each.
export function channelNotes(p) {
  const noted = p.channels.filter(c => c.note);
  return noted.length ? el('div', { class: 'note cr-notes' }, `* ${noted.map(c => `${c.label}: ${c.note}`).join('. ')}.`) : null;
}
