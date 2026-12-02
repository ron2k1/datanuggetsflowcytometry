// A run's cells per cluster and file, exact. A nugget's weight is the number of its file's kept
// cells it holds, so a cluster's cells are the sum of its nuggets' weights, and the plot payload
// leaves out the nuggets of weight 0, so these add up to the run's kept cells. The legend, the
// plot's header, status bar and point card, and the box plots count cells here, in the Nuggets and
// the Cells views alike: the Cells view's points are a sample, so counting them gives no cells.
import { fmtInt, fmtPct, plural } from './format.js';

const totals = new WeakMap();
const NONE = { cells: 0, nuggets: 0 };
// The space that glues a number to the word after it, so a wrapped line never parts them.
export const NBSP = '\u00a0';

/**
 * One pass over the plot payload's nuggets, kept per payload.
 * @param {{ cluster: number[], weight: number[], file?: number[] }} N  the plot payload's nuggets
 * @returns {{ total: number, nuggets: number, byCluster: Map<number, { cells: number, nuggets: number }>,
 *   byFile: Map<number, number>, byClusterFile: Map<number, Map<number, number>> }}
 */
export function cellTotals(N) {
  let T = totals.get(N);
  if (T) return T;
  const { cluster, weight, file } = N;
  const byCluster = new Map(), byFile = new Map(), byClusterFile = new Map();
  let total = 0;
  for (let i = 0; i < weight.length; i++) {
    const w = weight[i], c = cluster[i];
    total += w;
    const k = byCluster.get(c) || { cells: 0, nuggets: 0 };
    k.cells += w;
    k.nuggets++;
    byCluster.set(c, k);
    if (!file) continue;
    const f = file[i];
    byFile.set(f, (byFile.get(f) || 0) + w);
    const m = byClusterFile.get(c) || new Map();
    m.set(f, (m.get(f) || 0) + w);
    byClusterFile.set(c, m);
  }
  T = { total, nuggets: weight.length, byCluster, byFile, byClusterFile };
  totals.set(N, T);
  return T;
}

// Cluster c's cells and nuggets; none for a cluster without nuggets.
export const clusterOf = (T, c) => T.byCluster.get(c) || NONE;
// a as a share of b, '12.6%'; a dash when b is 0.
export const share = (a, b) => (b ? fmtPct((100 * a) / b) : '–');

/**
 * What the clusters drawn hold, cells first: '106,191 of 106,191 cells shown (4,000 nuggets)', or
 * '(8,000 sampled)' in the Cells view. The legend's summary and the plot's header both say it.
 * Each number is glued to the word after it (NBSP), so a number never wraps away from its word.
 * @param {ReturnType<typeof cellTotals>} T
 * @param {number[]} drawn  the clusters drawn
 * @param {Map<number, number>} points  the points per cluster of the view's source
 * @param {'nuggets'|'cells'} src
 */
export function shownText(T, drawn, points, src) {
  let cells = 0, n = 0;
  for (const c of drawn) { cells += clusterOf(T, c).cells; n += points.get(c) || 0; }
  const pts = src === 'cells' ? `${fmtInt(n)} sampled` : plural(n, 'nugget');
  return `${fmtInt(cells)}${NBSP}of ${fmtInt(T.total)}${NBSP}cells shown (${pts.replace(' ', NBSP)})`;
}
