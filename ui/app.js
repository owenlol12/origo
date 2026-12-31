const $ = (s) => document.querySelector(s);
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const root = document.documentElement;
const fail = (err) => { $('#msg').textContent = err.message; };
const api = () => window.pywebview.api; // the methods of Api in app.py

// ---------- what to make ----------
let formats = [];
// Per-mode choices. Keep format IDs separate from options because Zip is both a kind and a format.
const memory = { mode: 'links', links: {}, files: {} };
const mine = () => memory[memory.mode];
let writing;
const remember = () => { clearTimeout(writing); writing = setTimeout(() => api().save({ choices: memory }).catch(fail), 250); };
const picked = (name) => document.querySelector(`input[name=${name}]:checked`)?.value;

// Slide a group's bead to the chosen option.
function settle(group, jump) {
  const bead = group.querySelector('.bead'), on = group.querySelector('label:has(:checked)');
  if (!on?.offsetWidth) return; // nothing picked, or not on screen
  if (jump) bead.style.transition = 'none';
  Object.assign(bead.style, { width: on.offsetWidth + 'px', height: on.offsetHeight + 'px', opacity: 1,
    transform: `translate(${on.offsetLeft}px, ${on.offsetTop}px)` });
  if (jump) { bead.offsetWidth; bead.style.transition = ''; }
}
const settleAll = (jump) => document.querySelectorAll('.pick').forEach((g) => settle(g, jump));

const current = () => formats.find((f) => f.id === picked('format'));

function showFormat(jump) {
  const f = current(), prefs = mine();
  if (!prefs[f.id] || typeof prefs[f.id] !== 'object') prefs[f.id] = {}; // older versions stored zip: 'zip'
  const was = prefs[f.id];
  (prefs.selected ??= {})[f.kind] = f.id; remember();
  $('#detail').textContent = f.detail;
  $('#choices').innerHTML = f.choices.map((c) => {
    const on = c.options.some(([value]) => value === was[c.id]) ? was[c.id] : c.default;
    return `<fieldset><legend>${{ resolution: 'Resolution', depth: 'Bit depth', rate: 'Sample rate', group: 'Make' }[c.id]}</legend>
      <div class="pick bar small"><i class="bead"></i>${c.options.map(([value, label]) => `<label>
        <input type="radio" name="${c.id}" value="${value}" ${value === on ? 'checked' : ''}><span>${esc(label)}</span></label>`).join('')}</div>
      ${c.hints?.[on] ? `<p class="hint">${esc(c.hints[on])}</p>` : ''}</fieldset>`;
  }).join('');
  $('#surroundRow').hidden = !f.surround;
  $('#surround').checked = !!was.surround;
  settle($('#formats'), jump === true);
  document.querySelectorAll('#choices .pick').forEach((g) => settle(g, true));
}
function showKind(jump) {
  const kind = picked('kind'), list = formats.filter((f) => f.kind === kind && !(memory.mode === 'files' ? f.linksOnly : f.filesOnly));
  mine().kind = kind;
  $('#everythingName').textContent = kind === 'image' ? 'Save the whole gallery' : 'Save the whole playlist or channel';
  $('#everythingHelp').textContent = kind === 'image' ? 'Off stops at 50 images per link.' : `Off saves one ${kind === 'audio' ? 'track' : 'video'} per link.`;
  const chosen = mine().selected?.[kind] ?? mine()[kind];
  const on = list.find((f) => f.id === chosen) || list[0];
  $('#formats').innerHTML = '<i class="bead"></i>' + list.map((f) => `<label>
    <input type="radio" name="format" value="${f.id}" ${f === on ? 'checked' : ''}><b>${esc(f.name)}</b><small>${esc(f.codec)}</small></label>`).join('');
  $('#formats').hidden = $('#formatLegend').hidden = list.length === 1; // a zip is a zip: nothing to pick
  settle($('#kinds'), jump === true);
  showFormat(true); count();
}
function showMode(jump) {
  const files = memory.mode === 'files';
  $(`input[name=mode][value=${memory.mode}]`).checked = true;
  $('#links').hidden = files; $('#files').hidden = !files; $('#everythingRow').hidden = files; $('#trashRow').hidden = !files;
  document.querySelectorAll('.local').forEach((l) => { l.hidden = !files; });
  // Older versions remembered this switch but never acted on it. Require a fresh opt-in.
  $('#trash').checked = !!memory.files.moveToTrash;
  $('#everything').checked = !!memory.links.everything;
  $(`input[name=kind][value=${mine().kind || 'video'}]`).checked = true;
  $('#msg').textContent = '';
  settle($('#modes'), jump === true);
  showKind(true); count();
}
const setMode = (mode) => { memory.mode = mode; showMode(); remember(); };
$('#modes').onchange = () => setMode(picked('mode'));
$('#kinds').onchange = showKind;
$('#formats').onchange = showFormat;
$('#choices').onchange = (e) => {
  const { name, value } = e.target;
  mine()[current().id][name] = ['depth', 'group'].includes(name) ? value : Number(value);
  const pick = e.target.closest('.pick'), hint = pick.nextElementSibling;
  if (hint) hint.textContent = current().choices.find((c) => c.id === name).hints[value];
  remember(); settle(pick);
};
$('#surround').onchange = (e) => { mine()[current().id].surround = e.target.checked; remember(); };
$('#everything').onchange = (e) => { memory.links.everything = e.target.checked; remember(); };
$('#trash').onchange = (e) => { memory.files.moveToTrash = e.target.checked; remember(); };
addEventListener('resize', () => settleAll(true));

// ---------- settings ----------
let settings = {}, home = '';
const switches = ['askEachTime', 'notify', 'explainQuality', 'findLyrics'];
const updateHelp = {
  auto: 'Checks daily while open. Installs after jobs finish.',
  suggest: 'Checks daily while open. You choose when to install.',
  manual: 'Checks only when you ask.',
};
function showSettings(s) {
  settings = s;
  const path = s.outDir.startsWith(home + '/') ? '~' + s.outDir.slice(home.length) : s.outDir;
  $('#folderName').textContent = s.askEachTime ? 'Asks every time' : path;
  $('#folderName').title = s.askEachTime ? '' : s.outDir;
  $('#folderPath').textContent = path;
  for (const id of switches) $('#' + id).checked = s[id];
  $('#updateMode').value = s.updateMode;
  $('#updateHelp').textContent = updateHelp[s.updateMode];
  $('#browser').value = s.browser;
  $(`input[name=appearance][value=${s.appearance}]`).checked = true;
  settle($('#appearance'));
}
const save = (change) => api().save(change).then(showSettings).catch(fail);
// The Mac's own folder picker. Returns the chosen path, or null if it was cancelled.
const chooseFolder = () => api().pick_folder();

$('#change').onclick = $('#changeToo').onclick = async () => {
  $('#msg').textContent = '';
  try { const outDir = await chooseFolder(); if (outDir) await save({ outDir, askEachTime: false }); } catch (err) { fail(err); }
};
for (const id of switches) $('#' + id).onchange = (e) => save({ [id]: e.target.checked });
$('#browser').onchange = (e) => save({ browser: e.target.value });
$('#finderAction').onchange = async (e) => {
  const toggle = e.target;
  toggle.disabled = true;
  try { toggle.checked = await api().finder_action(toggle.checked); }
  catch (err) { toggle.checked = !toggle.checked; fail(err); }
  finally { toggle.disabled = false; }
};
$('#updateMode').onchange = async (e) => {
  const mode = $('#updateMode');
  mode.disabled = true;
  try {
    showSettings(await api().save({ updateMode: e.target.value }));
    await showUpdates();
  } catch (err) { mode.value = settings.updateMode; fail(err); }
  finally { mode.disabled = false; }
};
$('#appearance').onchange = () => save({ appearance: picked('appearance') });

function openSettings(open) {
  $('#settings').hidden = !open; $('#saved').hidden = open;
  if (open) { settle($('#appearance'), true); showUpdates(); }
}
$('#done').onclick = () => openSettings(false);
addEventListener('keydown', (e) => {
  if (e.key === 'Escape') openSettings(false);
  if (e.key === '/' && !e.target.matches('textarea, input') && !$('#search').hidden) { e.preventDefault(); $('#search').focus(); }
});

// ---------- audio quality ----------
// Says what a choice can't do for the sound. Your own files are asked about before converting. A link is only known
// once it has been read, so its note arrives while it's being saved and never holds it up.
let awaited = [], popups = Promise.resolve(); // the job ids of each Download still to hear about
// One note at a time, so a link's note can't take over the one a file is waiting on.
const inTurn = (ask) => { const next = popups.then(ask); popups = next.catch(() => {}); return next; };
const shortName = (f) => (f.name === 'M4A' ? `M4A (${f.codec})` : f.name);
async function explain(note, go, instead, cancel) {
  const box = $('#quality');
  $('#qualityTitle').textContent = note.title; $('#qualityText').textContent = note.text;
  $('#qualityGo').textContent = go;
  $('#qualityInstead').textContent = instead; $('#qualityInstead').hidden = !instead;
  $('#qualityCancel').hidden = !cancel;
  $('#qualityMute').checked = false;
  box.returnValue = '';
  box.showModal();
  await new Promise((resolve) => { box.onclose = resolve; });
  if ($('#qualityMute').checked) await save({ explainQuality: false });
  return box.returnValue;
}
function hear(id, j) {
  const ids = awaited.find((set) => set.has(id));
  if (!j.advice || !ids) return;
  awaited = awaited.filter((set) => set !== ids); // once for each Download, however many links it had
  inTurn(async () => {
    if (!settings.explainQuality) return;
    const { instead } = j.advice;
    const answer = await explain(j.advice, `Keep ${shortName({ name: j.label[0], codec: j.label[1] })}`, instead ? `Also save as ${instead.name}` : '', false);
    if (answer === 'instead') { await api().instead(id); await poll(); }
  }).catch(fail);
}

// ---------- updates ----------
let updateTimer, updates = { available: [] }, dismissed;
const noticeKey = (u) => u.restart || u.checked;
let notesVersion;
$('#releaseNotes').ontoggle = async () => {
  if (!$('#releaseNotes').open) return;
  const version = notesVersion;
  $('#notesBody').textContent = 'Loading…';
  try {
    const notes = await api().release_notes();
    if (version === notesVersion) $('#notesBody').textContent = notes;
  } catch (err) { $('#notesBody').textContent = err.message; }
};
$('#whatsNew').onclick = () => { openSettings(true); $('#releaseNotes').open = true; };
async function showUpdates() {
  clearTimeout(updateTimer);
  try {
    const u = updates = await api().update_state(), busy = u.status === 'checking' || u.status === 'updating';
    $('#updateText').textContent = u.text || `Origo ${u.version}`;
    $('#versions').textContent = [u.text && `Origo ${u.version}`, ...Object.entries(u.tools).map((t) => t.join(' '))].filter(Boolean).join(', ');
    const date = new Date(u.checked * 1000);
    $('#lastCheck').textContent = u.checked ? 'Last checked ' + date.toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : '';
    const action = u.restart ? 'Restart now' : u.available.length ? 'Update now' : 'Check now';
    $('#updateButton').textContent = $('#updateAction').textContent = action;
    $('#updateButton').disabled = busy; $('#updateButton').hidden = busy;
    const offer = u.restart || (settings.updateMode === 'suggest' && u.available.length);
    const next = u.restart || u.available.find((n) => n.name === 'origo')?.version;
    $('#whatsNew').hidden = !next || busy;
    if (notesVersion !== (next || u.version)) {
      notesVersion = next || u.version;
      $('#releaseNotes summary').textContent = 'What’s new in Origo ' + notesVersion;
      $('#releaseNotes').ontoggle();
    }
    $('#notice').hidden = u.status !== 'updating' && (busy || !offer || dismissed === noticeKey(u));
    $('#updateAction').hidden = $('#later').hidden = busy;
    $('#noticeText').textContent = u.text;
    const starting = !u.checked && !u.text && settings.updateMode !== 'manual';
    updateTimer = setTimeout(showUpdates, busy || starting ? 700 : 60000);
  } catch (err) { fail(err); }
}
function checkUpdates(install) {
  dismissed = undefined;
  return api().check_updates(install).then(() => setTimeout(showUpdates, 150)).catch(fail);
}
$('#updateButton').onclick = $('#updateAction').onclick = () => updates.restart
  ? api().restart().catch(fail) : checkUpdates(!!updates.available.length || settings.updateMode === 'auto');
$('#later').onclick = () => { dismissed = noticeKey(updates); $('#notice').hidden = true; };

// ---------- files to convert ----------
let files = []; // { path, name }
function showFiles() {
  $('#list').innerHTML = files.map((f, i) => `<li><span title="${esc(f.path)}">${esc(f.name)}</span>
    <button type="button" class="pill" data-drop="${i}" aria-label="Remove ${esc(f.name)}">Remove</button></li>`).join('');
  count();
}
function addFiles(more) { // app.py calls this too, when files are dropped on the window or the Dock icon
  if (more.length && memory.mode !== 'files') setMode('files');
  const suits = { folder: ['zip'], document: ['document', 'zip'], pdf: ['image', 'document', 'zip'], image: ['image', 'zip'], media: ['video', 'audio', 'zip'] };
  if (more.length && !files.length && !suits[more[0].kind].includes(picked('kind'))) { // pick a type that can work
    $(`input[name=kind][value=${suits[more[0].kind][0]}]`).checked = true; showKind();
  }
  const paths = new Set(files.map((f) => f.path));
  for (const f of more) if (!paths.has(f.path)) { paths.add(f.path); files.push(f); }
  showFiles();
}
$('#choose').onclick = async () => {
  $('#msg').textContent = '';
  try { addFiles(await api().pick_files()); } catch (err) { fail(err); }
};
$('#list').onclick = (e) => {
  if (e.target.dataset.drop === undefined) return;
  files.splice(e.target.dataset.drop, 1); showFiles();
};
const holdsFiles = (e) => [...(e.dataTransfer?.types || [])].includes('Files');
let depth = 0;
addEventListener('dragenter', (e) => { if (holdsFiles(e)) { depth++; root.classList.add('dragging'); if (memory.mode !== 'files') setMode('files'); } });
addEventListener('dragleave', (e) => { if (holdsFiles(e) && --depth <= 0) { depth = 0; root.classList.remove('dragging'); } });
addEventListener('dragover', (e) => { if (holdsFiles(e)) e.preventDefault(); });
addEventListener('drop', (e) => {
  if (!holdsFiles(e)) return;
  e.preventDefault(); depth = 0; root.classList.remove('dragging'); // app.py gets the same drop, with the real paths
});

// ---------- starting ----------
const links = $('#links');
function count() {
  const some = memory.mode === 'files', n = some ? files.length : new Set(links.value.split(/\s+/).filter((w) => /^https?:\/\//.test(w))).size;
  const zip = some && picked('kind') === 'zip', what = zip ? 'item' : some ? 'file' : 'link';
  $('#goText').textContent = (zip ? 'Zip' : some ? 'Convert' : 'Download') + (n > 1 || (zip && n) ? ` ${n} ${what}${n > 1 ? 's' : ''}` : '');
}
links.oninput = count;
// Return starts a new line, so Cmd+Return starts the work, from anywhere.
addEventListener('keydown', (e) => { if (e.key === 'Enter' && e.metaKey) { e.preventDefault(); if (!$('#go').disabled) $('#f').requestSubmit(); } });
// Pasting a link works wherever the cursor is.
addEventListener('paste', (e) => {
  const text = e.clipboardData.getData('text');
  if (e.target.matches('textarea, [type=search]') || !/https?:\/\//.test(text)) return;
  e.preventDefault(); setMode('links');
  links.value = (links.value.trim() + '\n' + text.trim()).trim() + '\n'; count();
});
$('#f').onsubmit = async (e) => {
  e.preventDefault();
  $('#msg').textContent = '';
  $('#go').disabled = true;
  try {
    const outDir = settings.askEachTime ? await chooseFolder() : undefined;
    if (outDir !== null) { // null means the picker was cancelled: do nothing
      const f = current(), what = { ...mine()[f.id], format: f.id, outDir };
      if (memory.mode === 'files') {
        const paths = files.map((x) => x.path);
        const note = settings.explainQuality && await api().advice({ ...what, files: paths });
        const { instead } = note || {};
        // The note may have been turned off while this one waited its turn.
        const answer = note ? await inTurn(() => (settings.explainQuality
          ? explain(note, `Convert to ${shortName(f)}`, instead ? `Convert to ${instead.name}` : '', true) : 'go')) : 'go';
        if (answer) {
          const chosen = answer === 'instead' ? { ...instead.opts, format: instead.format, outDir } : what;
          await api().convert({ ...chosen, files: paths, trash: $('#trash').checked });
          files = []; showFiles();
        }
      } else {
        const ids = await api().download({ ...what, links: links.value, everything: $('#everything').checked });
        if (f.kind === 'audio') awaited.push(new Set(ids));
        links.value = '';
      }
      await poll();
    }
  } catch (err) { fail(err); }
  $('#go').disabled = false; count();
};

// ---------- saved ----------
const ended = (j) => ['done', 'error', 'cancelled'].includes(j.status);
const states = { queued: 'Waiting', downloading: 'Downloading', paused: 'Paused', converting: 'Converting', done: 'Done', error: 'Failed', cancelled: 'Cancelled' };
const icon = (d) => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${d}"/></svg>`;
const art = { audio: icon('M4 10v4M8 6v12M12 9v6M16 4v16M20 10v4'), video: icon('M8 5.5v13l11-6.5z'),
  image: icon('M4 5h16v14H4zM4 16l5-5 4 4 3-3 4 4'), document: icon('M6 3h8l4 4v14H6zM9 12h6M9 16h6'), zip: icon('M5 4h14v16H5zM12 4v3M12 9v2M12 13v2') };

// Compact actions stay on the row they affect.
const button = (what, data, d) => `<button type="button" class="act" title="${what}" aria-label="${what}" ${data}>${icon(d)}</button>`;
const find = (id, i) => button('Show in Finder', `data-reveal="${id}" data-index="${i}"`, 'M10.5 4a6.5 6.5 0 1 1 0 13a6.5 6.5 0 0 1 0-13M15.2 15.2L20 20');

function timeLeft(s) {
  if (s >= 3600) return `${Math.floor(s / 3600)}h ${Math.floor(s % 3600 / 60)}m left`;
  return s >= 60 ? `${Math.round(s / 60)}m left` : s ? `${s}s left` : '';
}

// A row is a picture, three lines of text and the actions. Anything extra goes underneath.
function row(id, j) {
  const one = j.files.length === 1, over = ended(j), first = j.files[0];
  const pct = !over && j.status !== 'queued' && j.progress > 0 ? ` ${Math.round(j.progress)}%` : '';
  const name = (one && first.name) || j.title || j.url.replace(/^https?:\/\/(www\.)?/, '');
  const line = (list, kind = '') => `<div class="meta ${kind}" title="${esc(list.join(', '))}">${list.map((t) => `<span>${esc(t)}</span>`).join('')}</div>`;
  const second = first ? first.specs.split(' · ') : over ? j.label : [...j.label, j.speed, timeLeft(j.left)].filter(Boolean);
  const third = !over ? `<div class="track"><i style="transform:scaleX(${j.progress / 100})"></i></div>`
    : j.status === 'cancelled' ? line(['Cancelled'])
    : j.error ? `<div class="meta bad wrap">${esc(j.error)}</div>`
    : first?.source && first.source !== first.specs.split(' · lyrics from ')[0] ? line(`From ${first.source}`.split(' · ')) : '';
  const pause = j.status === 'paused' ? button('Resume download', `data-resume="${id}"`, 'M8 5v14l11-7z')
    : j.status === 'downloading' ? button('Pause download', `data-pause="${id}"`, 'M9 6v12M15 6v12') : '';
  const action = !over ? pause + button('Cancel', `data-cancel="${id}"`, 'M7 7l10 10M17 7L7 17')
    : j.status !== 'done' ? button('Try again', `data-retry="${id}"`, 'M19 12a7 7 0 1 1-2.2-5.1M17 3v4h-4')
    : one ? find(id, 0) : '<span></span>';
  return `<div class="art">${j.cover ? `<img src="${covers.get(id)?.src || ''}" alt="">` : art[j.kind] || art.video}</div>
  <div class="text">
    <div class="name"><b title="${esc(j.url || name)}">${esc(name)}</b>${over ? '' : `<span class="meta">${states[j.status]}${pct}</span>`}</div>
    ${line(second)}${third}
  </div>
  <div class="actions">${action}</div>
  ${j.files.filter((f) => f.warning).map((f) => `<div class="more meta bad wrap">${esc(one ? f.warning : `${f.name}: ${f.warning}`)}</div>`).join('')}
  ${j.note ? `<div class="more meta wrap">${esc(j.note)}</div>` : ''}
  ${(over && j.offers || []).map((o) => `<div class="more"><span class="meta wrap">${esc(o.text)}</span>
    <button type="button" class="pill" data-accept="${id}" data-offer="${o.id}">${esc(o.button)}</button></div>`).join('')}
  ${one ? '' : j.files.map((f, i) => `<div class="more"><span class="file" title="${esc(f.name)}">${esc(f.name)}</span>${find(id, i)}</div>`).join('')}`;
}
$('#jobs').onclick = (e) => {
  const { reveal, index, cancel, pause, resume, retry, accept, offer } = e.target.closest('button')?.dataset || {};
  if (pause || resume) api().pause(pause || resume, !!pause).then(poll).catch(fail);
  if (reveal) api().reveal(reveal, Number(index)).catch(fail);
  if (cancel) api().cancel(cancel).then(poll).catch(fail);
  if (accept) api().accept(accept, offer).then(poll).catch(fail);
  if (retry) api().retry(retry).then(poll).catch(fail);
};

function search() {
  const words = $('#search').value.toLowerCase().split(/\s+/).filter(Boolean);
  for (const { el } of shown.values()) {
    const text = words.length ? el.textContent.toLowerCase() : '';
    el.hidden = !words.every((w) => text.includes(w));
  }
}
$('#search').oninput = search;

// Clearing only forgets the list, never the files, and can be undone for a few seconds.
let clearing = [], clearTimer;
async function forget() {
  clearTimeout(clearTimer); $('#toast').hidden = true;
  const ids = clearing;
  if (ids.length) await api().clear(ids).catch(fail);
  clearing = clearing.filter((id) => !ids.includes(id));
}
async function clearFinished() {
  await forget();
  clearing = [...shown].filter(([, r]) => ended(r)).map(([id]) => id);
  if (!clearing.length) return;
  $('#toastText').textContent = `Cleared ${clearing.length} from the list`; $('#toast').hidden = false;
  clearTimer = setTimeout(forget, 6000);
  poll();
}
$('#undo').onclick = () => { clearTimeout(clearTimer); clearing = []; $('#toast').hidden = true; started = false; poll(); };

const covers = new Map(); // job id -> { v, src }
const shown = new Map(); // job id -> { el, html, status, stable }
let timer, started = false, polling = false, refresh = false;
async function poll() {
  clearTimeout(timer);
  if (polling) { refresh = true; return; }
  polling = true;
  let again = true;
  try {
    const known = [...shown].filter(([, r]) => r.stable).map(([id]) => id);
    const jobs = await api().jobs(known), removed = new Set(clearing);
    const all = jobs.filter(([id]) => !removed.has(id)), ids = new Set(all.map(([id]) => id));
    for (const [id, { el }] of shown) if (!ids.has(id)) { el.remove(); shown.delete(id); covers.delete(id); }
    $('#empty').hidden = all.length > 0; $('#search').hidden = all.length < 6;
    if (all.length < 6) $('#search').value = '';
    // Bound each bridge message while avoiding a round trip per thumbnail on launch.
    const missing = all.filter(([id, j]) => j?.cover && covers.get(id)?.v !== j.cover);
    for (let i = 0; i < missing.length; i += 24) {
      const batch = missing.slice(i, i + 24);
      const images = await api().covers(batch.map(([id]) => id));
      for (const [id, j] of batch) if (images[id]) covers.set(id, { v: j.cover, src: images[id] });
    }
    for (const [id, j] of all) {
      if (!j) continue;
      hear(id, j);
      let was = shown.get(id);
      if (!was) {
        was = { el: document.createElement('li'), status: j.status };
        was.el.className = started ? 'job new' : 'job'; $('#jobs').prepend(was.el); shown.set(id, was);
      }
      const html = row(id, j);
      if (html !== was.html) was.el.innerHTML = was.html = html; // leave unchanged rows alone, so focus stays put
      if (started && was.status !== j.status && ended(j)) $('#status').textContent = `${j.title || 'Download'}: ${states[j.status]}`;
      was.status = j.status;
      was.stable = (j.status === 'done' || j.status === 'error') && !j.offers.length;
    }
    search();
    again = all.some(([, j]) => j && !ended(j));
    started = true;
  } catch (err) { fail(err); }
  polling = false;
  if (refresh) { refresh = false; return poll(); }
  if (again) timer = setTimeout(poll, document.hidden ? 3000 : 700); // slower while the window is covered
}
addEventListener('visibilitychange', () => { if (!document.hidden && started) poll(); });

// ---------- start ----------
// The toolbar and the menus, from app.py.
function command(name) {
  if (name === 'settings') openSettings($('#settings').hidden);
  if (name === 'check_updates') { openSettings(true); checkUpdates(settings.updateMode === 'auto'); }
  if (name === 'clear') { openSettings(false); clearFinished(); }
  if (name === 'links') { setMode('links'); links.focus(); }
  if (name === 'files') { setMode('files'); $('#choose').click(); }
}
async function start() {
  try {
    const r = await api().begin();
    formats = r.formats;
    $('#finderAction').checked = !!r.finder;
    Object.assign(memory, r.settings.choices);
    home = r.home; showSettings(r.settings); showMode(true); settleAll(true); poll(); showUpdates();
    if (r.files.length) addFiles(r.files);
    await api().page_ready();
  } catch (err) { fail(err); }
}
// Right-clicking only does something useful in the links box.
addEventListener('contextmenu', (e) => { if (!e.target.matches('textarea, [type=search]')) e.preventDefault(); });
if (window.pywebview?.api?.begin) start(); else addEventListener('pywebviewready', start);
