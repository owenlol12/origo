// Exercise the real form handlers and capture what pywebview would send to Python.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

function form() {
  const requests = [], nodes = new Map();
  function node(selector) {
    if (!nodes.has(selector)) nodes.set(selector, { value: '', querySelector: () => null });
    return nodes.get(selector);
  }
  const api = { convert: async (data) => requests.push(JSON.parse(JSON.stringify(data))), jobs: async () => [] };
  const context = vm.createContext({
    window: {}, document: { querySelector: node, querySelectorAll: () => [], createElement: () => ({ remove() {} }) },
    addEventListener() {}, setTimeout() {}, clearTimeout() {},
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../ui/app.js'), 'utf8'), context);
  context.window.pywebview = { api };
  node('input[name=kind]:checked').value = node('input[name=format]:checked').value = 'zip';
  vm.runInContext(`
    formats = [{ id: 'zip', kind: 'zip', choices: [{ id: 'group', default: 'one',
      options: [['one', 'One zip'], ['each', 'One per item']] }] }];
    memory.files = { kind: 'zip', zip: 'zip', trash: true };
    setMode('files');
    addFiles([{path: 'a', kind: 'folder'}, {path: 'b', kind: 'folder'}]);
  `, context);
  const submit = async () => {
    await node('#f').onsubmit({ preventDefault() {} });
    return requests.at(-1);
  };
  return { node, submit, api, run: (code) => vm.runInContext(code, context) };
}

test('finished rows stay put, covers are batched and cleared rows disappear', async () => {
  const { node, api, run } = form(), batches = [], requests = [];
  node('#jobs').prepend = () => {};
  const rows = Array.from({ length: 50 }, (_, i) => [String(i), {
    status: 'done', files: [], title: 'Image', label: ['PNG'], url: '', offers: [], cover: 1,
  }]);
  api.jobs = async (known) => {
    requests.push([...known]);
    return rows.map(([id, j]) => [id, known.includes(id) ? null : j]);
  };
  api.covers = async (ids) => {
    batches.push(ids.length);
    return Object.fromEntries(ids.map((id) => [id, 'data:image/jpeg;base64,AA==']));
  };
  await run('poll()');
  assert.deepEqual(batches, [24, 24, 2]);
  assert.equal(run('shown.size'), 50);
  const first = run("shown.get('0').el");
  rows.pop();
  await run('poll()');
  assert.equal(requests[1].length, 50);
  assert.equal(run('shown.size'), 49);
  assert.equal(run("shown.get('0').el"), first);
  assert.equal(run('covers.size'), 49);
  assert.deepEqual(batches, [24, 24, 2]);
  assert.equal(node('#msg').textContent, '');
});

test('one archive per item survives a format refresh and reaches Python', async () => {
  const { node, submit } = form();
  node('#choices').onchange({ target: { name: 'group', value: 'each', closest: () => node('#choices') } });
  node('#kinds').onchange();
  assert.deepEqual(await submit(), { format: 'zip', group: 'each', files: ['a', 'b'], trash: false });
});

test('moving originals needs a new opt-in and then reaches Python', async () => {
  const { node, submit } = form();
  const toggle = node('#trash');
  assert.equal(toggle.checked, false);
  toggle.checked = true;
  toggle.onchange({ target: toggle });
  assert.equal((await submit()).trash, true);
});

test('suggest updates offers a choice, Later dismisses only this check, and restart is explicit', async () => {
  const { api, run, node } = form(), checks = [];
  const state = { version: '1.1.0', checked: 1234, status: 'idle', tools: {}, restart: '',
    available: [{ name: 'origo', version: '1.2.0' }], text: 'Origo 1.2.0 available.' };
  api.update_state = async () => state;
  api.check_updates = async (install) => checks.push(install);
  api.restart = async () => checks.push('restart');
  run("settings.updateMode = 'suggest'");
  await run('showUpdates()');
  assert.equal(node('#notice').hidden, false);
  assert.equal(node('#noticeText').textContent, state.text);
  assert.equal(node('#updateAction').textContent, 'Update now');
  assert.match(node('#lastCheck').textContent, /^Last checked /);
  node('#later').onclick();
  await run('showUpdates()');
  assert.equal(node('#notice').hidden, true);
  assert.equal(node('#updateButton').textContent, 'Update now');
  state.checked += 86400;
  await run('showUpdates()');
  assert.equal(node('#notice').hidden, false);
  assert.deepEqual(checks, []);
  await node('#updateAction').onclick();
  assert.deepEqual(checks, [true]);
  state.status = 'updating';
  await run('showUpdates()');
  assert.equal(node('#notice').hidden, false);
  assert.equal(node('#updateAction').hidden, true);
  assert.equal(node('#later').hidden, true);
  assert.equal(node('#updateButton').disabled, true);
  Object.assign(state, { status: 'idle', available: [], restart: '1.2.0', text: 'Origo 1.2.0 is ready to open.' });
  await run('showUpdates()');
  assert.equal(node('#updateAction').textContent, 'Restart now');
  assert.equal(node('#updateAction').hidden, false);
  assert.deepEqual(checks, [true]);
  await node('#updateAction').onclick();
  assert.deepEqual(checks, [true, 'restart']);
});

test('the mode selector saves each choice and checks respect the selected mode', async () => {
  const { api, node } = form(), checks = [], modes = [];
  api.save = async (change) => {
    modes.push(change.updateMode);
    return { ...change, outDir: '/test', appearance: 'system' };
  };
  api.update_state = async () => ({ status: 'idle', version: '1.1.0', available: [], tools: {} });
  api.check_updates = async (install) => checks.push(install);
  for (const value of ['manual', 'suggest', 'auto']) {
    await node('#updateMode').onchange({ target: { value } });
    assert.equal(node('#updateMode').value, value);
    assert.ok(node('#updateHelp').textContent);
    assert.equal(node('#updateButton').textContent, 'Check now');
    await node('#updateButton').onclick();
  }
  assert.deepEqual(modes, ['manual', 'suggest', 'auto']);
  assert.deepEqual(checks, [false, false, true]);
});

test('pause and resume act on the selected download and leave Cancel available', async () => {
  const { node, api, run } = form(), calls = [];
  api.pause = async (id, paused) => calls.push([id, paused]);
  const html = (status) => run(`row('job1', { status:'${status}', progress:35, files:[], title:'Clip', label:['WAV'], offers:[] })`);
  for (const [status, action] of [['downloading', 'pause'], ['paused', 'resume']]) {
    const output = html(status);
    assert.match(output, new RegExp('data-' + action + '="job1"'));
    assert.match(output, /data-cancel="job1"/);
    node('#jobs').onclick({ target: { closest: () => ({ dataset: { [action]: 'job1' } }) } });
  }
  assert.doesNotMatch(html('converting'), /data-pause|data-resume/);
  assert.deepEqual(calls, [['job1', true], ['job1', false]]);
});

test('release notes are rendered as text and Finder errors restore the old switch', async () => {
  const { node, api, run } = form();
  api.update_state = async () => ({ version:'1.1.0', status:'idle', tools:{}, available:[{name:'origo', version:'1.2.0'}] });
  api.release_notes = async () => '<a>text only</a>';
  await run('showUpdates()');
  assert.match(node('#releaseNotes summary').textContent, /1\.2\.0/);
  node('#releaseNotes').open = true;
  await node('#releaseNotes').ontoggle();
  assert.equal(node('#notesBody').textContent, '<a>text only</a>');
  assert.equal(node('#notesBody').innerHTML, undefined);
  const toggle = node('#finderAction');
  toggle.checked = true;
  api.finder_action = async () => { throw new Error('An edited action exists'); };
  await toggle.onchange({target: toggle});
  assert.equal(toggle.checked, false);
  assert.equal(toggle.disabled, false);
  assert.equal(node('#msg').textContent, 'An edited action exists');
});

// Stands in for the <dialog>. Each time it opens, note what it shows, then close it with the next answer.
function dialog(node) {
  const box = node('#quality'), seen = [], answers = [];
  box.showModal = () => {
    seen.push({
      text: node('#qualityText').textContent, go: node('#qualityGo').textContent,
      instead: node('#qualityInstead').hidden ? '' : node('#qualityInstead').textContent,
      cancel: !node('#qualityCancel').hidden,
    });
    const [answer, mute] = answers.shift() ?? ['go'];
    setImmediate(() => {
      box.returnValue = answer;
      node('#qualityMute').checked = !!mute;
      box.onclose();
    });
  };
  return { seen, answers };
}

const saved = { outDir: '/out', updateMode: 'auto', appearance: 'system', browser: '' };

function audioForm(mode) {
  const page = form(), { node, run, api } = page;
  node('input[name=kind]:checked').value = 'audio';
  node('input[name=format]:checked').value = 'wav';
  run(`formats = [{ id: 'wav', kind: 'audio', name: 'WAV', codec: 'PCM', detail: '', choices: [] }];
    memory.links = { kind: 'audio', audio: 'wav' }; memory.files = { kind: 'audio', audio: 'wav' };
    settings = { explainQuality: true, outDir: '/out' };
    files = []; setMode('${mode}')`);
  node('#jobs').prepend = () => {};
  api.save = async (change) => ({ ...saved, explainQuality: true, ...change });
  run('settings.askEachTime = true');
  api.pick_folder = async () => '/out';
  return { ...page, ...dialog(node) };
}

test('your own files are asked about first: convert, take the advice or cancel, and mute', async () => {
  const { node, api, run, submit, seen, answers } = audioForm('files');
  const asked = [], converted = [];
  const note = { title: 'T', text: 'Some detail is gone.', instead: { format: 'm4a', opts: { surround: false }, name: 'M4A (AAC)' } };
  api.advice = async (data) => { asked.push([...data.files]); return note; };
  api.convert = async (data) => converted.push(JSON.parse(JSON.stringify(data)));
  const choose = async (...answer) => {
    answers.push(answer);
    run("files = []; addFiles([{ path: 'x', name: 'x', kind: 'media' }, { path: 'y', name: 'y', kind: 'media' }])");
    await node('#f').onsubmit({ preventDefault() {} });
  };
  await choose('go');
  assert.deepEqual(asked, [['x', 'y']]);
  assert.deepEqual(seen[0], { text: note.text, go: 'Convert to WAV', instead: 'Convert to M4A (AAC)', cancel: true });
  assert.deepEqual([converted[0].format, converted[0].files, converted[0].outDir], ['wav', ['x', 'y'], '/out']);
  assert.equal(run('files.length'), 0);
  await choose('instead');
  assert.deepEqual([converted[1].format, converted[1].surround, converted[1].files, converted[1].outDir],
    ['m4a', false, ['x', 'y'], '/out']);
  await choose(''); // Cancel or Escape: nothing is converted and the files stay chosen
  assert.equal(converted.length, 2);
  assert.equal(run('files.length'), 2);
  assert.equal(run('settings.explainQuality'), true);
  await choose('go', true);
  await new Promise(setImmediate);
  assert.equal(run('settings.explainQuality'), false);
  await choose('go');
  assert.deepEqual([seen.length, asked.length, converted.length], [4, 4, 4]);
});

test('advice without a better choice offers no other button', async () => {
  const { node, api, run, seen } = audioForm('files');
  api.advice = async () => ({ title: 'T', text: 'Words', instead: null });
  run("addFiles([{ path: 'x', name: 'x', kind: 'media' }])");
  await node('#f').onsubmit({ preventDefault() {} });
  assert.equal(seen[0].instead, '');
});

test('a link is explained once for each Download, without holding it up', async () => {
  const { node, api, run, seen, answers } = audioForm('links');
  const again = [], rows = [];
  const job = (id, extra) => [id, { status: 'converting', progress: 0, files: [], title: id, label: ['WAV', 'PCM'], url: '',
    offers: [], cover: 0, ...extra }];
  const advice = { title: 'T', text: 'Already compressed.', instead: { name: 'M4A (AAC)' } };
  api.jobs = async () => rows;
  api.instead = async (id) => again.push(id);
  const download = async (ids) => {
    api.download = async () => ids;
    node('#links').value = 'https://example.com/a';
    await node('#f').onsubmit({ preventDefault() {} });
  };
  const hear = async () => {
    await run('poll()');
    await run('popups');
  };
  await download(['a', 'b']);
  assert.equal(seen.length, 0); // the download is queued before anything is known about it
  rows.push(job('a', {}), job('b', {}), job('old', { advice }));
  await hear();
  assert.equal(seen.length, 0); // nothing read yet, and nothing for a job from before
  answers.push(['instead']);
  rows.splice(0, 2, job('a', { advice }), job('b', { advice }));
  await hear();
  await hear();
  assert.deepEqual(seen, [{ text: advice.text, go: 'Keep WAV', instead: 'Also save as M4A (AAC)', cancel: false }]);
  assert.deepEqual(again, ['a']);
  await download(['c']);
  rows.push(job('c', { advice }));
  await hear();
  assert.equal(seen.length, 2);
  assert.deepEqual(again, ['a']);
  run('settings.explainQuality = false');
  await download(['d']);
  rows.push(job('d', { advice }));
  await hear();
  assert.equal(seen.length, 2);
});

test('a link note waits its turn behind the question about your own files', async () => {
  const { node, api, run } = audioForm('links');
  const box = node('#quality'), shown = [], rows = [];
  let close;
  box.showModal = () => {
    shown.push(node('#qualityText').textContent);
    close = () => { box.returnValue = ''; box.onclose(); };
  };
  const tick = () => new Promise(setImmediate);
  api.download = async () => ['a'];
  api.jobs = async () => rows;
  node('#links').value = 'https://example.com/a';
  await node('#f').onsubmit({ preventDefault() {} });
  api.advice = async () => ({ title: 'T', text: 'About your file.', instead: null });
  run("setMode('files'); addFiles([{ path: 'x', name: 'x', kind: 'media' }])");
  const converting = node('#f').onsubmit({ preventDefault() {} });
  await tick();
  rows.push(['a', { status: 'converting', progress: 0, files: [], title: 'a', label: ['WAV', 'PCM'], url: '', offers: [],
    cover: 0, advice: { title: 'T', text: 'About the link.', instead: null } }]);
  await run('poll()');
  await tick();
  assert.deepEqual(shown, ['About your file.']);
  close();
  await converting;
  await tick();
  assert.deepEqual(shown, ['About your file.', 'About the link.']);
  close();
});

test('a file with damaged sound is marked in its row, as text', () => {
  const { run } = form();
  const html = (names) => run(`row('job1', { status:'done', title:'A', label:['WAV'], offers:[], url:'',
    files: ${JSON.stringify(names)}.map((name) => ({ name, specs:'PCM', source:'AAC', warning:'<b>Damaged' })) })`);
  assert.match(html(['a.wav']), /bad wrap">&lt;b&gt;Damaged/);
  assert.match(html(['a.wav', 'b.wav']), /bad wrap">b\.wav: &lt;b&gt;Damaged/);
  assert.doesNotMatch(run(`row('job1', { status:'done', title:'A', label:['WAV'], offers:[], url:'',
    files:[{ name:'a.wav', specs:'PCM', source:'AAC' }] })`), /bad wrap/);
});
