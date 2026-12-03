'use strict';
// Exercise startup and file selection against the bundled Android UI.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {parseHTML} = require('linkedom');
const assets = path.join(__dirname, '../android/app/src/main/assets');
const {document, Event} = parseHTML(fs.readFileSync(path.join(assets, 'index.html'), 'utf8'));
const source = fs.readFileSync(path.join(assets, 'app.js'), 'utf8');
for (const dialog of document.querySelectorAll('dialog')) {
  dialog.showModal = () => {dialog.open = true;};
  dialog.close = () => {dialog.open = false;};
}
for (const select of document.querySelectorAll('select')) {
  let value = '';
  Object.defineProperty(select, 'value', {get: () => value, set: next => {value = next;}});
}
const node = id => document.getElementById(id);
const sharedKey = 'shared:0123456789abcdef0123456789abcdef/Money.sqlite3';
let current = {
  dataset: '', dataset_name: '', datasets: ['Money.sqlite3'],
  files: [
    {key: 'Money.sqlite3', name: 'Money.sqlite3', location: 'Local - on this phone'},
    {key: sharedKey, name: 'Money.sqlite3', location: 'Shared copy'},
    {key: 'document:abc', name: 'Energy.sqlite3', location: 'Documents/Energy.sqlite3'}
  ],
  flows: [], accounts: [], vocabulary: {accounts: [], units: [], categories: [], tags: [], names: [], statuses: []},
  device: {files: [{key: sharedKey, name: 'Money', dataset: 'shared-money'}], peers: [], enabled: false},
  peer_file: {}, as_of: '2026-12-01 12:00:00', basis: 'Including Pending', undo: '', redo: ''
};
const calls = [];
const window = {
  scrollTo() {}, addEventListener() {},
  FlowExperimental: class {changed() {} reset() {} setActive() {} pause() {} flushPreferences() {}},
  FlowNative: {request(id, payload) {
    const {action, args} = JSON.parse(payload);
    calls.push({action, args});
    let result;
    if (action === 'pick_open') result = {canceled: true};
    else {
      if (action === 'open_dataset' || action === 'new_dataset' || action === 'open_document') {
        const key = action === 'new_dataset' ? args.name + '.sqlite3' : args.name || args.key;
        const file = current.files.find(f => f.key === key);
        current = {...current, dataset: key, dataset_name: file?.name || key};
      }
      if (action === 'peer_catalog') result = {catalog: [{name: 'Camp', dataset: 'camp-id', peer_id: 'peer', peer_name: 'Other phone'}]};
      else if (action === 'peer_join') {
        current = {...current, dataset: 'shared:camp/Camp.sqlite3', dataset_name: 'Camp.sqlite3'};
        result = {state: current};
      } else result = {state: current};
    }
    queueMicrotask(() => window.flowResponse(id, {ok: true, result}));
  }}
};
const context = vm.createContext({document, window, Event, console, setTimeout: () => 1, clearTimeout() {}});
const run = text => vm.runInContext(text, context);
const tick = () => new Promise(resolve => setImmediate(resolve));
const resetStartup = () => {
  current = {...current, dataset: '', dataset_name: ''};
  context.fresh = current;
  run('accept({state:fresh})');
};
(async () => {
  run(source);
  await tick();
  assert.deepEqual(calls.map(c => c.action), ['init', 'view']);
  assert.equal(node('files-heading').textContent, 'Open flow');
  assert(document.body.classList.contains('file-picker'));
  assert(node('files').classList.contains('active'));
  const rows = [...document.querySelectorAll('.dataset-item')];
  assert.deepEqual(rows.map(r => r.querySelector('.file-name-line>span').textContent), ['Energy', 'Money', 'Money']);
  assert.deepEqual(rows.map(r => r.querySelector('.file-kind').textContent), ['Local', 'Local', 'Shared']);
  assert.equal(node('new-file-fields').hidden, true);
  assert.doesNotMatch(node('dataset-list').textContent, /sqlite3|0123456789abcdef/);
  // Canceling a system picker neither creates a file nor leaves the chooser.
  node('open-file').dispatchEvent(new Event('click'));
  await tick();
  assert.equal(run('state.dataset'), '');
  assert(node('files').classList.contains('active'));
  rows[2].click();
  await tick();
  assert.deepEqual(calls.at(-1), {action: 'open_dataset', args: {name: sharedKey}});
  assert.equal(run('state.dataset'), sharedKey);
  assert(node('flows').classList.contains('active'));
  assert.equal(document.body.classList.contains('file-picker'), false);
  window.flowResume();
  assert.equal(run('state.dataset'), sharedKey);
  assert(node('flows').classList.contains('active'));
  // Fresh startup still lists the same files; the document identity is preserved.
  resetStartup();
  document.querySelector('.dataset-item').click();
  await tick();
  assert.deepEqual(calls.at(-1), {action: 'open_document', args: {key: 'document:abc'}});
  assert(node('flows').classList.contains('active'));
  resetStartup();
  node('new-file-toggle').dispatchEvent(new Event('click'));
  assert.equal(node('new-file-fields').hidden, false);
  node('new-dataset-name').value = 'Calories';
  node('new-dataset').dispatchEvent(new Event('click'));
  await tick();
  assert.deepEqual(calls.at(-1), {action: 'new_dataset', args: {name: 'Calories'}});
  assert.equal(run('state.dataset'), 'Calories.sqlite3');
  assert(node('flows').classList.contains('active'));
  assert.equal(node('new-file-fields').hidden, true);
  resetStartup();
  node('peer-catalog').dispatchEvent(new Event('click'));
  await tick();
  document.querySelector('.peer-join').click();
  await tick();
  assert.equal(calls.at(-1).action, 'peer_join');
  assert.equal(run('state.dataset'), 'shared:camp/Camp.sqlite3');
  assert(node('flows').classList.contains('active'));
  current = {...current, device: {...current.device, files: []}};
  resetStartup();
  const copies = [...document.querySelectorAll('.dataset-item')].filter(row => row.querySelector('.file-name-line>span').textContent === 'Money');
  assert.equal(copies.length, 2);
  assert(copies.every(row => row.querySelector('.file-kind').textContent === 'Local'));
  assert.notEqual(copies[0].querySelector('.file-label>.muted').textContent, copies[1].querySelector('.file-label>.muted').textContent, 'Stopped sharing keeps same-name local copies distinguishable');
  console.log('Android startup, explicit local/shared/document selection, create, join, and resume passed.');
})().catch(error => {console.error(error); process.exitCode = 1;});
