// A dataset's tab, 'dataset:<n>' (the store's datasetTab), opened from its row in the explorer:
// its name with its files, colour channels, events and size; what it lacks or adds against the
// dataset with the most files and where its files' stains differ; its colour channels with their
// stains; then every part of slot 'dataset.gate': render(dataset, tabState) -> Node, where
// tabState is this tab's S.view entry. The gate feature's part lists the files to tick and starts
// the gate. Each draw reads the dataset afresh, so a rename or a file added or deleted shows at
// once; the store closes the tab when a delete or a reload takes the dataset's last file.
import { el, docHead } from '../../shared/dom.js';
import { fmtBytes, fmtInt, plural, pyStrip } from '../../shared/format.js';
import { largest, diffNote, stainNote } from '../../shared/datasets.js';
import { S, datasets, datasetByTab } from '../../shared/store.js';
import { registerView, slotParts } from '../../shared/views.js';

// Each colour channel with its stains, trimmed as the server trims them, in the order the files
// first use them: one when the files stain it alike, none when no file names one.
const stainsOf = (d, c) => [...new Set(d.files.map(u => pyStrip(((u.columns || []).find(x => x.name === c) || {}).label || '')).filter(Boolean))];

// The colour channels, folded until opened; st.chans keeps it open across redraws.
function channelList(d, st) {
  return el('details', { class: 'more ds-chans', open: !!st.chans, ontoggle: e => { st.chans = e.target.open; } },
    el('summary', { text: 'Colour channels' }),
    el('div', { class: 'ds-chan-list' }, ...d.channels.map(c => {
      const stains = stainsOf(d, c);
      return el('span', { class: 'ds-chan' + (stains.length > 1 ? ' warn' : '') }, el('b', { text: c }),
        stains.length ? ' ' : null, stains.length ? el('span', { text: stains.join(' or ') }) : null);
    })));
}

function render(body, key) {
  const d = datasetByTab(key);
  if (!d) { body.append(el('div', { class: 'empty', text: 'This dataset has no files.' })); return; }
  // Starts empty: the gate form (slot 'dataset.gate') keeps its settings and ticks in st.form.
  const st = S.view[key] || (S.view[key] = {});
  const total = k => d.files.reduce((s, u) => s + (u[k] || 0), 0);
  const sub = [plural(d.files.length, 'file'), plural(d.channels.length, 'colour channel'), `${fmtInt(total('rows'))} events`, fmtBytes(total('bytes'))].join(' · ');
  const diff = diffNote(d, largest(datasets())), stains = stainNote(d);
  body.append(el('div', { class: 'doc' }, docHead(d.name, sub),
    diff ? el('div', { class: 'note ds-note', text: diff }) : null,
    stains ? el('div', { class: 'note warn ds-note', text: stains }) : null,
    d.channels.length ? channelList(d, st) : null,
    ...slotParts('dataset.gate').map(p => p.render(d, st))));
}

export function mount() {
  registerView('dataset', {
    title: key => { const d = datasetByTab(key); return { name: d ? d.name : 'Dataset', icon: 'folder' }; },
    crumbs: key => { const d = datasetByTab(key); return d ? ['Datasets', d.name] : ['Datasets']; },
    render,
  });
}
