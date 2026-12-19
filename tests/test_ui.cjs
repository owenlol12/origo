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
    window: {}, document: { querySelector: node, querySelectorAll: () => [] },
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
  return { node, submit };
}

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
