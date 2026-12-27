// A report's comparisons (docs/app/report.md): A, one or more clusters, against B, clusters or the
// rest of the run. Their names and the builder's live counts, and the checks POST
// /runs/{rid}/reports makes, in its words, so the builder says what the server would. Counts are
// shared/cells.js's, the ones the legend, the plot and the box plots tab count, summed over a set
// of clusters: sums of nugget weights, whole numbers, so they are exact and the same as the
// server's (features/report/numbers.py), which app/tests checks in Node.
import { REPORT_TITLE_MAX } from '../../shared/config.js';
import { fmtInt, pyStrip } from '../../shared/format.js';
import { cellTotals, share } from '../../shared/cells.js';

export const REST = 'rest';

// 'Cluster 3', 'Clusters 2+4', or the rest of the run ('Rest of the run' to start a line).
export function sideName(side, start = false) {
  if (side === REST) return start ? 'Rest of the run' : 'the rest of the run';
  return side.length === 1 ? `Cluster ${side[0]}` : `Clusters ${side.join('+')}`;
}
export const titleOf = (a, b) => `${sideName(a)} vs ${sideName(b)}`;
const sorted = s => [...s].sort((x, y) => x - y);
const sortedSide = s => (s === REST ? REST : sorted(s));

// A card's side A is Grouped (mode 'grouped'), its clusters pooled into one comparison;
// Separately ('separately'), one comparison per A cluster, in cluster order, against the same B;
// or Both ('both'), those and then the pooled one. A card without a mode is Grouped; the builder
// starts its cards on Both (newCard). splits: whether card c makes a comparison per A cluster.
// expand gives the comparisons the cards make, each with its card's index: what the request
// sends, what the faults and the cap count.
export const MODES = ['grouped', 'separately', 'both'];
export const modeOf = c => (MODES.includes(c.mode) ? c.mode : 'grouped');
export const newCard = (a = []) => ({ a, b: REST, mode: 'both' });
export const splits = c => modeOf(c) !== 'grouped' && c.a.length > 1;
const sidesOf = c => (!splits(c) ? [c.a] : [...sorted(c.a).map(k => [k]), ...(modeOf(c) === 'both' ? [c.a] : [])]);
export const expand = list => list.flatMap((c, card) => sidesOf(c).map(a => ({ a, b: c.b, card })));
// A card's name and title, first being the number of its first comparison among all of them:
// 'Comparison 2: Clusters 2+4 vs Cluster 7'; Separately 'Comparisons 4 to 6: clusters 1, 2, 3,
// each vs the rest of the run'; Both 'Comparisons 4 to 7: clusters 1, 2, 3, each, then together,
// vs the rest of the run'. A card with a side still empty has its name only.
export function cardName(c, first) {
  const n = sidesOf(c).length;
  return n > 1 ? `Comparisons ${first} to ${first + n - 1}` : `Comparison ${first}`;
}
export function cardTitle(c, first) {
  const name = cardName(c, first);
  if (!c.a.length || (c.b !== REST && !c.b.length)) return name;
  const how = modeOf(c) === 'both' ? 'each, then together,' : 'each';
  return splits(c) ? `${name}: clusters ${sorted(c.a).join(', ')}, ${how} vs ${sideName(sortedSide(c.b))}`
    : `${name}: ${titleOf(sorted(c.a), sortedSide(c.b))}`;
}
// Whether cluster c is on the side: in its list, or for the rest any cluster not in a.
export const inSide = (side, a) => (side === REST ? c => !a.includes(c) : c => side.includes(c));

// A side's cells (the sum of its nuggets' weights), the run's, its nugget count, and per file its
// cells (count) out of the file's kept cells (of): shared/cells.js's totals of its clusters, as
// the box plots tab counts one cluster's (cluster-panel/stats.js counts).
export function sideCounts(P, side, a) {
  const T = cellTotals(P.nuggets), has = inSide(side, a), per = new Map();
  let cells = 0, nuggets = 0;
  for (const [c, k] of T.byCluster) {
    if (!has(c)) continue;
    cells += k.cells;
    nuggets += k.nuggets;
    for (const [f, w] of T.byClusterFile.get(c) || []) per.set(f, (per.get(f) || 0) + w);
  }
  const files = (P.files || []).map(f => ({ number: f.number, count: per.get(f.number) || 0, of: T.byFile.get(f.number) || 0 }));
  return { cells, total: T.total, nuggets, files };
}
// The box plots tab's head under a cluster's name, for any side.
export const headLine = n => `${fmtInt(n.cells)} cells · ${share(n.cells, n.total)} of the run · ${fmtInt(n.nuggets)} nugget${n.nuggets === 1 ? '' : 's'}`;
// The builder's line under a side: 'Clusters 2+4: 14,273 cells, 13.3%'.
export function sideLabel(P, side, a) {
  return `${sideName(side, true)}: ${sideAmount(P, side, a)}`;
}
// The same line's count alone: '14,273 cells, 13.3%'.
export function sideAmount(P, side, a) {
  const n = sideCounts(P, side, a);
  return `${fmtInt(n.cells)} cells, ${share(n.cells, n.total)}`;
}

// An untitled report's name, on its PDF and in the run's list (numbers.py default_title).
export const reportTitle = (rid, title) => title || `Run ${rid}: cluster report`;

// The comparison the box plots tab opens the builder with.
export const clusterVsRest = c => newCard([c]);
// The one-click list: each cluster of ks against the rest, in cluster order, then every other comparison of list in
// its order: a card built by hand stays, a cluster against the rest is not repeated (nor added
// where a Separately or Both card against the rest compares it already), and a blank card (no
// cluster on either side) goes. A card the list held is kept as it is, the same object.
export function addEachVsRest(list, ks) {
  const one = c => c.b === REST && c.a.length === 1 && ks.includes(c.a[0]);
  const blank = c => !c.a.length && (c.b === REST || !c.b.length);
  const held = new Map(list.filter(one).map(c => [c.a[0], c]));
  const split = new Set(list.filter(c => c.b === REST && splits(c)).flatMap(c => c.a));
  return [...ks.filter(k => held.has(k) || !split.has(k)).map(k => held.get(k) || clusterVsRest(k)),
    ...list.filter(c => !one(c) && !blank(c))];
}

// What is wrong with comparison i (1 on), or null: the server's message for the first fault.
// ks are the run's clusters. A side is checked as sent; the request sorts it.
export function comparisonFault(c, i, ks) {
  const held = new Set(ks), k = Math.max(...ks);
  const side = (name, s) => {
    if (!s.length) return `Comparison ${i}: choose at least one cluster for ${name}.`;
    if (new Set(s).size !== s.length) return `Comparison ${i}: ${name} names a cluster twice.`;
    const gone = s.filter(x => !held.has(x)).sort((x, y) => x - y);
    return gone.length ? `Comparison ${i}: cluster ${gone[0]} is not in this run (clusters 1 to ${k}).` : null;
  };
  const a = side('A', c.a);
  if (a) return a;
  if (c.b === REST) return c.a.length === held.size ? `Comparison ${i}: A holds every cluster, so the rest is empty.` : null;
  const b = side('B', c.b);
  if (b) return b;
  return c.a.some(x => c.b.includes(x)) ? `Comparison ${i}: a cluster cannot be on both sides.` : null;
}
const keyOf = c => JSON.stringify([sorted(c.a), sortedSide(c.b)]);
// Each comparison's fault (null where it has none), in the order expand gives them, numbered
// among all of them, a repeat on the repeat, as the server names it; repeat marks the repeats.
function faultList(list, ks) {
  const all = expand(list), one = all.map((c, i) => comparisonFault(c, i + 1, ks));
  const seen = new Set(), repeat = all.map(() => false);
  all.forEach((c, i) => {
    if (one[i]) return;
    const key = keyOf(c);
    if (seen.has(key)) { one[i] = `Comparison ${i + 1} repeats an earlier one.`; repeat[i] = true; }
    seen.add(key);
  });
  return { all, one, repeat };
}
export const expandedFaults = (list, ks) => faultList(list, ks).one;
// Whether each card's fault (faults' each) is a repeat: an edit to an earlier card can make a
// card nobody touched repeat it (a tick in a Both card against the rest compares that cluster on
// its own), so the builder shows a repeat once any card was edited.
export function repeatCards(list, ks) {
  const { all, one, repeat } = faultList(list, ks), seen = list.map(() => false), rep = list.map(() => false);
  all.forEach((c, i) => {
    if (seen[c.card] || !one[i]) return;
    seen[c.card] = true;
    rep[c.card] = repeat[i];
  });
  return rep;
}
// Every card's fault (null where it has none): the first of its comparisons' (expandedFaults).
// Then the list's own: none, or more comparisons than cap.
export function faults(list, ks, cap) {
  const all = expand(list), one = expandedFaults(list, ks);
  const each = list.map(() => null);
  all.forEach((c, i) => { each[c.card] = each[c.card] || one[i]; });
  const whole = !all.length ? 'Add at least one comparison.'
    : all.length > cap ? `comparisons is ${all.length}; this server allows at most ${cap}.` : null;
  return { each, whole };
}

// The title as the server checks it: too long (counted in code points, before the strip) or a
// character that is not text; null when it passes. The server keeps it stripped, or none.
const NOT_TEXT = /[\p{Cc}\p{Cf}\p{Cs}\p{Co}\p{Cn}]/u;
export function titleFault(t) {
  const n = [...t].length;
  if (n > REPORT_TITLE_MAX) return `The title has ${n} characters; at most ${REPORT_TITLE_MAX}.`;
  return NOT_TEXT.test(t) ? 'The title can hold letters, numbers, spaces and punctuation only.' : null;
}
export const sentTitle = t => pyStrip(t) || null;
// The request body: the comparisons the cards make (expand), sides sorted, as the server keeps them.
export const requestOf = (title, list) => ({
  title: sentTitle(title),
  comparisons: expand(list).map(c => ({ a: sorted(c.a), b: sortedSide(c.b) })),
});
