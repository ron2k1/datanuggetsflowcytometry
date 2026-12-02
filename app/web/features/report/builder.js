// The report builder (docs/app/report.md): an optional title and the comparisons, each a card
// with A's clusters and B's (the rest of the run, or clusters), the cells each side holds under
// it, and the server's checks in its words. The draft lives in S.view['report:<rid>'], so it
// outlives a redraw and the tab's closing. A tick or a radio updates the cards in place; adding,
// removing or replacing cards redraws the form and puts the focus back on the control it was on.
import { el, fill, toast } from '../../shared/dom.js';
import { svg } from '../../shared/icons.js';
import { REPORT_TITLE_MAX } from '../../shared/config.js';
import { api } from '../../shared/api/index.js';
import { EV } from '../../shared/events.js';
import { emit, activity, addReport, reportsMax } from '../../shared/store.js';
import { REST, sideName, sideLabel, titleOf, addEachVsRest, faults, titleFault, requestOf, reportTitle } from './sides.js';

export const draftOf = (S, rid) => S.view[`report:${rid}`] || (S.view[`report:${rid}`] = { title: '', list: [], tried: false, busy: false });

// One cluster's tick box in a side's group: its colour and number, its name for a screen reader.
// held: ticked; off: a cluster the side cannot take (it is on the other side), still in the tab
// order with why, via note.
function tick(id, k, colour, held, off, note, onflip) {
  const box = el('input', {
    type: 'checkbox', id, checked: held, 'aria-label': `Cluster ${k}`,
    'aria-disabled': off ? 'true' : null, 'aria-describedby': off ? note : null,
    onclick: e => { if (box.getAttribute('aria-disabled') === 'true') e.preventDefault(); },
    onchange: () => onflip(k, box.checked),
  });
  return el('label', { class: 'rp-k', for: id }, box, el('i', { class: 'rp-sw', style: `background:${colour}` }), el('span', { text: String(k) }));
}

export function renderBuilder(host, { rid, P, draft, live, onCreated }) {
  const ks = P.clusters.map(c => c.cluster), colour = new Map(P.clusters.map(c => [c.cluster, c.color]));
  const cap = reportsMax(), base = `rp-${rid}`;
  const cards = [];
  const say = text => { live.textContent = ''; live.textContent = text; };
  const wholeErr = el('div', { class: 'note err rp-whole', id: `${base}-whole`, 'aria-live': 'assertive' });
  const titleErr = el('div', { class: 'note err', id: `${base}-title-err` });
  const count = el('small', { id: `${base}-title-n` });
  const title = el('input', {
    type: 'text', id: `${base}-title`, value: draft.title, maxlength: String(REPORT_TITLE_MAX * 2), autocomplete: 'off',
    placeholder: reportTitle(rid, null), 'aria-describedby': `${base}-title-n ${base}-title-err`,
    oninput: () => { draft.title = title.value; update(); },
  });
  const create = el('button', { type: 'button', class: 'btn primary', id: `${base}-create`, 'aria-describedby': `${base}-fix ${base}-whole`,
    html: svg('report') + '<span>Create PDF</span>', onclick: () => submit() });
  const fix = el('span', { class: 'rp-fix', id: `${base}-fix` });

  // One comparison's card; update() re-reads the draft into it.
  function card(c, i) {
    const id = `${base}-c${i}`, noteA = `${id}-in-b`, noteB = `${id}-in-a`;
    const legend = el('legend', { class: 'rp-legend' });
    const flipA = (k, on) => { c.a = on ? [...c.a, k] : c.a.filter(x => x !== k); c.edited = true; update(); say(`A: ${countA.textContent}`); };
    const flipB = (k, on) => { c.b = on ? [...c.b, k] : c.b.filter(x => x !== k); c.edited = true; c.pickB = false; update(); say(`B: ${countB.textContent}`); };
    const aBoxes = ks.map(k => tick(`${id}-a${k}`, k, colour.get(k), c.a.includes(k), false, noteA, flipA));
    const bBoxes = ks.map(k => tick(`${id}-b${k}`, k, colour.get(k), c.b !== REST && c.b.includes(k), false, noteB, flipB));
    const countA = el('div', { class: 'rp-count' }), countB = el('div', { class: 'rp-count' });
    const bList = el('div', { class: 'rp-ks', role: 'group', 'aria-label': `Comparison ${i + 1}, B's clusters` }, ...bBoxes);
    const kind = (value, text) => el('label', { class: 'check' }, el('input', {
      type: 'radio', name: `${id}-b`, id: `${id}-b-${value}`, value, checked: (c.b === REST) === (value === REST),
      onchange: () => {
        // Clusters for B starts it empty for the user to fill: pickB holds B's fault back until a
        // B cluster is ticked (and maybe unticked) or Create PDF is tried.
        c.pickB = value !== REST && c.b === REST;
        c.b = value === REST ? REST : (c.b === REST ? [] : c.b);
        c.edited = true; update(); say(`B: ${countB.textContent}`);
      },
    }), el('span', { text }));
    const err = el('div', { class: 'note err rp-err', id: `${id}-err` });
    const remove = el('button', { type: 'button', class: 'btn sm', id: `${id}-remove`, 'aria-label': `Remove comparison ${i + 1}`,
      html: svg('trash') + '<span>Remove</span>', onclick: () => {
        draft.list.splice(i, 1);
        draft.error = null;
        redraw(draft.list.length ? `${base}-c${Math.min(i, draft.list.length - 1)}-remove` : `${base}-add`);
        say(`Removed comparison ${i + 1}.`);
      } });
    const node = el('fieldset', { class: 'rp-cmp', id, 'aria-describedby': `${id}-err` }, legend,
      el('div', { class: 'rp-sides' },
        el('fieldset', { class: 'rp-side' }, el('legend', { text: 'A: one or more clusters' }),
          el('div', { class: 'rp-ks', role: 'group', 'aria-label': `Comparison ${i + 1}, A's clusters` }, ...aBoxes),
          el('div', { class: 'rp-why', id: noteA, text: 'A cluster in B cannot be in A too.' }), countA),
        el('fieldset', { class: 'rp-side' }, el('legend', { text: 'B: what A is held against' }),
          el('div', { class: 'rp-kind' }, kind(REST, 'The rest of the run'), kind('clusters', 'Clusters')),
          bList, el('div', { class: 'rp-why', id: noteB, text: 'A cluster in A cannot be in B too.' }), countB)),
      el('div', { class: 'rp-card-foot' }, err, remove));
    function sync(fault) {
      legend.textContent = `Comparison ${i + 1}${c.a.length && (c.b === REST || c.b.length) ? `: ${titleOf([...c.a].sort((x, y) => x - y), c.b === REST ? REST : [...c.b].sort((x, y) => x - y))}` : ''}`;
      aBoxes.forEach((lab, j) => { const box = lab.firstChild, off = c.b !== REST && c.b.includes(ks[j]); box.checked = c.a.includes(ks[j]); setOff(box, off, noteA); });
      // B's boxes are hidden while B is the rest, so none is off then (its note stays hidden)
      bBoxes.forEach((lab, j) => { const box = lab.firstChild, off = c.b !== REST && c.a.includes(ks[j]); box.checked = c.b !== REST && c.b.includes(ks[j]); setOff(box, off, noteB); });
      bList.hidden = c.b === REST;
      countA.textContent = c.a.length ? sideLabel(P, [...c.a].sort((x, y) => x - y), c.a) : 'No cluster in A yet.';
      countB.textContent = c.b === REST ? (c.a.length ? sideLabel(P, REST, c.a) : `${sideName(REST, true)}: every cluster not in A.`)
        : c.b.length ? sideLabel(P, [...c.b].sort((x, y) => x - y), c.a) : 'No cluster in B yet.';
      const waiting = c.pickB && !draft.tried && c.a.length > 0;  // B's pick to come, A's done
      const shown = fault && (c.edited || draft.tried) && !waiting ? fault : '';
      err.textContent = shown;
      node.classList.toggle('bad', !!shown);
    }
    return { node, sync };
  }
  const setOff = (box, off, note) => {
    if (off) { box.setAttribute('aria-disabled', 'true'); box.setAttribute('aria-describedby', note); } else { box.removeAttribute('aria-disabled'); box.removeAttribute('aria-describedby'); }
    box.parentNode.classList.toggle('off', off);
  };

  function update() {
    const { each, whole } = faults(draft.list, ks, cap);
    cards.forEach((cd, i) => cd.sync(each[i]));
    const tf = titleFault(draft.title), n = [...draft.title].length;
    count.textContent = `${n} of ${REPORT_TITLE_MAX} characters. Optional: without one, the PDF is called "${reportTitle(rid, null)}".`;
    titleErr.textContent = tf || '';
    title.classList.toggle('bad', !!tf);
    wholeErr.textContent = draft.error || (draft.tried && whole) || '';
    const bad = !!(whole || tf || each.some(Boolean)), wrong = each.filter(Boolean).length;
    fix.textContent = wrong ? `${wrong} comparison${wrong === 1 ? ' needs' : 's need'} a fix` : '';
    addBtn.setAttribute('aria-disabled', String(draft.list.length >= cap));
    const add = eachAdds();
    eachBtn.setAttribute('aria-disabled', String(!!add.why));
    if (add.over) eachBtn.setAttribute('aria-describedby', `${base}-cap`); else eachBtn.removeAttribute('aria-describedby');
    eachBtn.title = add.why || `Add a comparison of each cluster against the rest: ${add.n} more`;
    clear.hidden = !draft.list.length;
    create.setAttribute('aria-disabled', String(bad || draft.busy));
    create.title = draft.busy ? 'Sending the report…' : bad ? 'Fix what is marked first.' : `Make a PDF of ${draft.list.length} comparison${draft.list.length === 1 ? '' : 's'}`;
    return { each, whole, tf };
  }

  async function submit() {
    if (draft.busy) return;
    draft.tried = true;
    draft.error = null;
    const { each, whole, tf } = update();
    if (whole || tf || each.some(Boolean)) {
      const first = tf ? title : each.findIndex(Boolean) >= 0 ? document.getElementById(`${base}-c${each.findIndex(Boolean)}-a${ks[0]}`) : null;
      (first || create).focus();
      say(tf || whole || each.find(Boolean));
      return;
    }
    draft.busy = true;
    update();
    try {
      const res = await api.startReport(rid, requestOf(draft.title, draft.list));
      addReport(res.report);
      emit(EV.jobStarted, { res, what: `report ${res.report.id} of run ${rid}`, open: false });
      activity(`${rid}: report ${res.report.id} queued, ${draft.list.length} comparison${draft.list.length === 1 ? '' : 's'}`);
      say(`Report ${res.report.id} is being made.`);
      draft.tried = false;
      onCreated(res.report);
    } catch (e) {
      draft.error = e.message;
      toast(e.message, true);
    } finally {
      draft.busy = false;
      update();
    }
  }

  // Redraws the form for a new list of cards, then focuses the control with id focusId.
  function redraw(focusId) {
    cards.length = 0;
    draft.list.forEach((c, i) => cards.push(card(c, i)));
    fill(list, cards.map(cd => cd.node));
    update();
    const to = focusId && document.getElementById(focusId);
    if (to) to.focus();
  }

  const list = el('div', { class: 'rp-cmps' });
  const capText = `A report holds at most ${cap} comparisons on this server.`;
  const capNote = el('div', { class: 'note rp-cap', id: `${base}-cap`,
    text: ks.length > cap ? `${capText} This run has ${ks.length} clusters, so pick them one by one.` : capText });
  const addBtn = el('button', { type: 'button', class: 'btn', id: `${base}-add`, 'aria-describedby': `${base}-cap`,
    html: svg('plus') + '<span>Add comparison</span>', onclick: () => {
      if (draft.list.length >= cap) { say(capText); return; }
      draft.list.push({ a: [], b: REST });
      redraw(`${base}-c${draft.list.length - 1}-a${ks[0]}`);
      say(`Added comparison ${draft.list.length}.`);
    } });
  // One comparison per cluster against the rest, ahead of the cards built by hand, which stay
  // (sides.addEachVsRest). Off, with why, when that passes the cap (trial: 24) or adds nothing.
  function eachAdds() {
    const list = addEachVsRest(draft.list, ks), n = list.filter(c => !draft.list.includes(c)).length;
    const over = list.length > cap;
    const why = over ? `That makes ${list.length} comparisons; a report holds at most ${cap} on this server.`
      : !n ? 'Each cluster against the rest is in the list already.' : null;
    return { list, n, over, why };
  }
  const eachBtn = el('button', { type: 'button', class: 'btn', id: `${base}-each`, html: svg('boxes') + '<span>Each cluster vs the rest</span>',
    onclick: () => {
      const add = eachAdds();
      if (add.why) { say(add.why); return; }
      draft.list = add.list;
      draft.error = null;
      redraw(`${base}-each`);
      say(`Added ${add.n} comparison${add.n === 1 ? '' : 's'}: each cluster against the rest of the run.`);
    } });
  const clear = el('button', { type: 'button', class: 'btn', id: `${base}-clear`, html: svg('close') + '<span>Clear</span>', onclick: () => {
    draft.list = [];
    draft.error = null;
    draft.tried = false;
    redraw(`${base}-add`);
    say('No comparisons left.');
  } });
  host.append(el('div', { class: 'rp-builder' },
    el('label', { class: 'field rp-title', for: `${base}-title` }, el('span', { text: 'Title' }), title, count, titleErr),
    list,
    el('div', { class: 'rp-actions' }, addBtn, eachBtn, clear),
    capNote,
    el('div', { class: 'rp-create' }, create, fix,
      el('div', { class: 'rp-create-text' }, el('span', { text: 'The PDF is made on the server and listed below with the run\'s reports, ready to download.' }), wholeErr))));
  redraw(null);
}
