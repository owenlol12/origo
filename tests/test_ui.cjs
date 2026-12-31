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

test('advice covers the first chosen audio file, and an old answer never replaces a new one', async () => {
  const { node, api, run } = form(), waiting = [];
  api.advice = (data) => new Promise((resolve) => waiting.push({ data, resolve }));
  run(`formats = [{ id: 'wav', kind: 'audio', detail: '', choices: [{ id: 'depth', default: '24',
    options: [['16', '16-bit'], ['24', '24-bit']], hints: { 16: 'Small', 24: 'Quiet' } }] }]`);
  node('input[name=kind]:checked').value = 'audio';
  node('input[name=format]:checked').value = 'wav';
  run('showKind()');
  assert.match(node('#choices').innerHTML, /Quiet/);
  const first = waiting.length - 1, hint = {};
  node('#choices').onchange({ target: { name: 'depth', value: '16', closest: () => ({ querySelector: () => null, nextElementSibling: hint }) } });
  assert.equal(hint.textContent, 'Small');
  assert.equal(waiting.at(-1).data.depth, '16');
  assert.equal(waiting.at(-1).data.file, 'a');
  waiting.at(-1).resolve('New');
  await new Promise(setImmediate);
  waiting[first].resolve('Old');
  await new Promise(setImmediate);
  assert.match(node('#advice').textContent, /New$/);
});

test('a saved file shows its quality note as text', () => {
  const { run } = form();
  const html = run(`row('job1', { status:'done', files:[{ name:'a.wav', specs:'PCM', source:'AAC', quality:'<b>No gain' }],
    title:'A', label:['WAV'], offers:[], url:'' })`);
  assert.match(html, /&lt;b&gt;No gain/);
});
