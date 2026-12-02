// The Live cells step's rows, one per channel the user filters on: {role, channel, keep}. The
// first two are the roles the package names channels for by their names, a viability dye and
// CD45; "Add a channel" appends rows with no role, up to one per channel offered. A channel is a
// $PnN or null (None), keep the side of the line kept. A row is named after the marker it
// filters, and no two rows share a name. Plain data in, plain data out, so
// app/tests/test_livecells_web.py runs this module in Node.
import { isScatter, isTime } from '../../shared/channels.js';

export const ROLES = [
  { role: 'viability', name: 'Viability dye', what: 'a viability dye', keep: '<' },
  { role: 'cd45', name: 'CD45', what: 'CD45', keep: '>' },
];
const ADDED_KEEP = '>';

/** A channel the filters offer: a marker, so neither forward nor side scatter (the package's
 * scatter rule) nor the time channel. A file with no scatter, as from a mass cytometer, has every
 * channel but Time offered. The server takes any channel; the step only offers markers. */
export const canFilter = pnn => !isTime(pnn) && !isScatter(pnn);

/** @param {{pnn: string, pns: string}[]} channels  @returns the channels offered, in order */
export const filterChannels = channels => channels.filter(c => canFilter(c.pnn));

/** The marker a channel holds: its $PnS, else its $PnN (also for a $PnN channels doesn't list).
 * @param {{pnn: string, pns: string}[]} channels  @param {string} pnn */
export const markerName = (channels, pnn) => {
  const c = channels.find(x => x.pnn === pnn);
  return (c && c.pns && c.pns.trim()) || pnn;
};

/** A channel in full, "$PnS ($PnN)", or its $PnN when it has no $PnS. */
export const fullName = (channels, pnn) => { const m = markerName(channels, pnn); return m === pnn ? pnn : `${m} (${pnn})`; };

/** A channel by its marker, or in full when another channel of the file carries the same marker,
 * as the -A and -H of one stain can. */
export const channelName = (channels, pnn) => {
  const m = markerName(channels, pnn);
  return channels.some(c => c.pnn !== pnn && markerName(channels, c.pnn) === m) ? fullName(channels, pnn) : m;
};

/** The two role rows, each on the package's suggestion when the filters take it. */
export const startRows = suggested => ROLES.map(r => {
  const c = suggested && suggested[r.role];
  return { role: r.role, channel: c && canFilter(c) ? c : null, keep: r.keep };
});

export const addRow = rows => [...rows, { role: null, channel: null, keep: ADDED_KEEP }];

/** rows without row i; a role row stays (it goes to None instead). */
export const removeRow = (rows, i) => (rows[i] && rows[i].role ? rows : rows.filter((_, j) => j !== i));

/**
 * Each row's name, what it filters, in row order; no two rows share one. A row on a channel reads
 * as that channel (channelName): its marker, or in full when the marker is ambiguous in the file
 * or is another row's name, such as the CD45 channel in an added row while the CD45 row is on
 * None. A row on None says what it is for: a role row its role ("Viability dye", "CD45"), an
 * added row "Channel n", n counting the added rows up to it.
 * @param {{role: string|null, channel: string|null}[]} rows
 * @param {{pnn: string, pns: string}[]} channels  the file's, for the $PnS
 */
export function rowNames(rows, channels) {
  const first = rows.map((r, i) => (r.channel ? channelName(channels, r.channel)
    : r.role ? ROLES.find(x => x.role === r.role).name
      : `Channel ${rows.slice(0, i + 1).filter(x => !x.role).length}`));
  return rows.map((r, i) => (r.channel && first.some((n, j) => j !== i && n === first[i])
    ? fullName(channels, r.channel) : first[i]));
}

/** The name of row, put in place i of rows (rowNames). */
export const rowName = (row, i, rows, channels) => rowNames(rows.map((r, j) => (j === i ? row : r)), channels)[i];

/** How many rows the step offers: one per channel offered, or the server's cap when lower. */
export const maxRows = (offered, cap) => (cap > 0 ? Math.min(offered, cap) : offered);

/** The channels chosen, in row order. */
export const chosen = rows => rows.map(r => r.channel).filter(Boolean);

/** The channels chosen in rows other than row i. */
export const taken = (rows, i) => new Set(rows.filter((r, j) => j !== i && r.channel).map(r => r.channel));

/** The channels chosen in more than one row. */
export function clashes(rows) {
  const seen = new Set(), twice = new Set();
  for (const c of chosen(rows)) (seen.has(c) ? twice : seen).add(c);
  return [...twice];
}

/**
 * One Filter per row that has a channel with a histogram and a line, in row order, with the
 * row's side. lines holds each channel's raw line value by $PnN.
 * @param {{role: string|null, channel: string|null, keep: string}[]} rows
 * @param {Object<string, number>} lines
 * @param {(pnn: string) => boolean} hasHist
 */
export const rowFilters = (rows, lines, hasHist) => rows.flatMap(r =>
  (r.channel && hasHist(r.channel) && lines[r.channel] != null ? [{ column: r.channel, op: r.keep, value: lines[r.channel] }] : []));
