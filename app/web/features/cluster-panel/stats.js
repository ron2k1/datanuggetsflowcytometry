// The cluster panel's numbers (docs/app/cluster-panel.md), from the plot and cells payloads: a
// cluster's cells per sample group or file, exact, since a nugget's weight is its cell count; and
// its boxes from the sampled cells, each standing for its file's kept / sampled cells, because
// cells.csv takes the same number from every file whatever its size; and the violins' densities
// of the same weighted values.
import { BOX_MIN_CELLS, VIOLIN_GRID } from '../../shared/config.js';
import { cellTotals, clusterOf } from '../../shared/cells.js';

// Quantile q of xs, sorted ascending, with weights ws. Value i sits at its weight's midpoint,
// (C_i - w_i / 2) / W; q interpolates between the two values around it and takes the first or
// last value outside them. Equal weights give the Hazen rule, (i - 0.5) / n.
export function quantile(xs, ws, q) {
  const n = xs.length;
  let W = 0;
  for (let i = 0; i < n; i++) W += ws[i];
  let cum = 0, before = 0;
  for (let i = 0; i < n; i++) {
    const p = (cum + ws[i] / 2) / W;
    if (q <= p) return i === 0 ? xs[0] : xs[i - 1] + ((xs[i] - xs[i - 1]) * (q - before)) / (p - before);
    cum += ws[i];
    before = p;
  }
  return xs[n - 1];
}

// The box of values xs with weights ws: weighted quartiles, and whiskers at the most extreme
// values within 1.5 IQR of the box (Tukey). null below BOX_MIN_CELLS values.
export function boxStats(xs, ws) {
  const n = xs.length;
  if (n < BOX_MIN_CELLS) return null;
  const order = Array.from({ length: n }, (_, i) => i).sort((a, b) => xs[a] - xs[b]);
  const x = order.map(i => xs[i]), w = order.map(i => ws[i]);
  const [q1, median, q3] = [0.25, 0.5, 0.75].map(q => quantile(x, w, q));
  const iqr = q3 - q1, lf = q1 - 1.5 * iqr, uf = q3 + 1.5 * iqr;
  // q1 and q3 lie within the values, so some value is inside each fence. An interpolated q1 can
  // sit in a gap with no value between it and its fence; the whisker then stays at the box.
  const lo = Math.min(x.find(v => v >= lf), q1), hi = Math.max(x.findLast(v => v <= uf), q3);
  return { n, q1, median, q3, lo, hi };
}

// How the panel splits a flow run: its sample groups in the payload's order (the reference group,
// the first kept file's, first), or each file when it has none. None without files, which no
// longer happens: only a general run's plot had none, and the server now answers 409 for it.
function splits(P) {
  if (!P.files) return [];
  if (P.groups && P.groups.length) {
    return P.groups.map((g, gi) => ({ key: `g:${g}`, label: g, gi, files: new Set(P.files.filter(f => f.group === g).map(f => f.number)) }));
  }
  return P.files.map(f => ({ key: `f:${f.number}`, label: `F${f.number} ${f.name}`, file: f.number, files: new Set([f.number]) }));
}
const partOf = s => ({ key: s.key, label: s.label, gi: s.gi, file: s.file });

// Cluster c's cells (the sum of its nuggets' weights, shared/cells.js), the run's, its nugget
// count, and per group or file its cells (count) out of that part's kept cells (of).
export function counts(P, c) {
  const T = cellTotals(P.nuggets), { cells, nuggets } = clusterOf(T, c);
  const inC = T.byClusterFile.get(c) || new Map();
  const parts = splits(P).map(s => {
    let count = 0, of = 0;
    for (const n of s.files) { count += inC.get(n) || 0; of += T.byFile.get(n) || 0; }
    return { ...partOf(s), count, of };
  });
  return { cells, total: T.total, nuggets, parts };
}

// What each sampled cell stands for: its file's kept cells (the sum of the file's nugget weights)
// over the file's cells in the payload. 1 without file numbers, which no longer happens: only a
// general run's payloads lacked them, and the server now answers 409 for those.
export function cellWeights(P, cells) {
  const out = new Float64Array(cells.n).fill(1);
  if (!cells.file || !P.nuggets.file) return out;
  const kept = cellTotals(P.nuggets).byFile, sampled = new Map();
  for (const f of cells.file) sampled.set(f, (sampled.get(f) || 0) + 1);
  for (let i = 0; i < cells.n; i++) {
    const f = cells.file[i];
    out[i] = (kept.get(f) || sampled.get(f)) / sampled.get(f);
  }
  return out;
}

// Cluster c's boxes of one column of the sampled cells (col[i] is cell i's value), weighted by w:
// all its cells, then each group or file, with the cells each was drawn from (n); and the rest of
// the run, every other cluster's cells with all groups together, to hold it against. With
// withVals, for the violins, each also keeps its values sorted ascending with their weights,
// { xs, ws } (allVals, restVals, a part's vals): 16 bytes a value, some 600 bytes per sampled
// cell over r3's 32 markers, so the box charts ask for them only when they draw violins. Equal
// values keep the cells' order, as boxStats's own sort does, so the boxes are the same to the
// last bit either way.
export function boxes(P, cells, col, c, w, withVals = false) {
  const idx = [], others = [];
  for (let i = 0; i < cells.n; i++) (cells.cluster[i] === c ? idx : others).push(i);
  const box = (from, keep) => {
    const at = [];
    for (const i of from) if (keep(i)) at.push(i);
    if (withVals) at.sort((a, b) => col[a] - col[b]);
    const xs = at.map(i => col[i]), ws = at.map(i => w[i]);
    return { n: xs.length, stats: boxStats(xs, ws), ...(withVals && { vals: { xs, ws } }) };
  };
  const all = box(idx, () => true), rest = box(others, () => true);
  const parts = splits(P).map(s => ({ ...partOf(s), ...box(idx, i => s.files.has(cells.file[i])) }));
  return { all: all.stats, n: all.n, rest: rest.stats, restN: rest.n, parts,
    ...(withVals && { allVals: all.vals, restVals: rest.vals }) };
}

// The violin of values xs, sorted ascending, with weights ws and box s (boxStats of the same
// values): a Gaussian kernel density at G points evenly spaced from the smallest value to the
// largest, so the violin ends at its values. Each value counts its weight, out of W. The
// bandwidth is Silverman's, h = 0.9 x min(sd, IQR / 1.34) x n_eff^(-1/5), with the weighted sd,
// the box's IQR (the sd alone when the IQR is 0) and n_eff = W^2 / sum(w^2), Kish's effective
// count, which is n with equal weights. The values are binned onto the points first, as R's
// density() bins them: each weight split between the two points either side of its value by
// nearness (linear binning), so every value reaches the points and a few far values that stretch
// the range can't hide the bulk between two points. The density at a point is then the kernel
// sum over the points' binned weights. The points are h / VIOLIN_GRID.perBandwidth apart or
// closer, at least VIOLIN_GRID.min of them, but never more than VIOLIN_GRID.max: far values then
// leave them further apart, and the binning still gives every value's weight to them. null without a box, or when the values are all equal: their
// weighted mean can miss them in its last digit and leave a tiny sd, so the range decides.
export function density(xs, ws, s) {
  const n = xs.length;
  if (!s || !(xs[n - 1] > xs[0])) return null;
  let W = 0, W2 = 0, sum = 0;
  for (let i = 0; i < n; i++) { W += ws[i]; W2 += ws[i] * ws[i]; sum += ws[i] * xs[i]; }
  const mean = sum / W;
  let ss = 0;
  for (let i = 0; i < n; i++) ss += ws[i] * (xs[i] - mean) ** 2;
  const sd = Math.sqrt(ss / W), iqr = s.q3 - s.q1;
  const h = 0.9 * (iqr > 0 ? Math.min(sd, iqr / 1.34) : sd) * ((W * W) / W2) ** -0.2;
  if (!(h > 0)) return null;
  const lo = xs[0], hi = xs[n - 1];
  const G = Math.min(VIOLIN_GRID.max, Math.max(VIOLIN_GRID.min, Math.ceil((hi - lo) / (h / VIOLIN_GRID.perBandwidth)) + 1));
  const step = (hi - lo) / (G - 1), norm = W * h * Math.sqrt(2 * Math.PI);
  const c = new Float64Array(G);
  for (let i = 0; i < n; i++) {
    const p = (xs[i] - lo) / step, j = Math.min(Math.floor(p), G - 1);
    if (j === G - 1) { c[j] += ws[i]; continue; }
    const f = p - j;
    c[j] += ws[i] * (1 - f);
    c[j + 1] += ws[i] * f;
  }
  const K = new Float64Array(G);
  for (let m = 0; m < G; m++) { const z = (m * step) / h; K[m] = Math.exp(-0.5 * z * z); }
  // As numpy's linspace: k steps from the first value, the last point the last value itself.
  const at = new Array(G), d = new Array(G);
  for (let k = 0; k < G; k++) {
    let t = 0;
    for (let j = 0; j < G; j++) t += c[j] * K[k > j ? k - j : j - k];
    at[k] = k === G - 1 ? hi : k * step + lo;
    d[k] = t / norm;
  }
  return { at, d };
}

// Where a cluster's box sits against the rest's: 'high' with its median above the rest's upper
// quartile, 'low' below its lower one, else 'mid'. null without both boxes.
export function level(box, rest) {
  if (!box || !rest) return null;
  return box.median > rest.q3 ? 'high' : box.median < rest.q1 ? 'low' : 'mid';
}
