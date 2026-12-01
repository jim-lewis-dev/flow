'use strict';
// Run the real form and graph handlers against the shipped markup.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {parseHTML} = require('linkedom');
const assets = path.join(__dirname, '../android/app/src/main/assets');
const {document, Event} = parseHTML(fs.readFileSync(path.join(assets, 'index.html'), 'utf8'));
for (const dialog of document.querySelectorAll('dialog')) {
  dialog.showModal = () => {dialog.open = true; dialog.setAttribute('open', '');};
  dialog.close = () => {dialog.open = false; dialog.removeAttribute('open'); dialog.dispatchEvent(new Event('close'));};
}
// linkedom lacks the writable select.value property supplied by WebView.
for (const select of document.querySelectorAll('select')) {
  let value = select.querySelector('option[selected],option')?.textContent || '';
  Object.defineProperty(select, 'value', {get: () => value, set: next => {value = next;}});
}
const source = fs.readFileSync(path.join(assets, 'app.js'), 'utf8');
const calls = [];
const data = {start: '2026-10-01 00:00:00', end: '2026-10-02 00:00:00', series: [
  {name: 'Battery', units: 'Wh', points: [['2026-10-01 00:00:00', '100', '100']]},
  {name: 'Laptop', units: 'Wh', points: [['2026-10-01 00:00:00', '20', '20']]}
]};
let now = new Date(2026, 11, 1, 9, 8, 7);
class Clock extends Date {
  constructor(...args) { super(...(args.length ? args : [now.getTime()])); }
  static now() { return now.getTime(); }
}
const context = vm.createContext({document, Event, console, Date: Clock,
  setTimeout: () => 1, clearTimeout() {}, connectCalendar() {},
  flowChoices: {close() {}}, experimental: {reset() {}}, bindDateInput() {},
  api: async (action, args) => {
    calls.push({action, args});
    if (action === 'copy_flow') {
      const original = JSON.parse(run('JSON.stringify(state.flows[0])'));
      const record = {...original, flow_id: 'copy'};
      return {record, state: {dataset: 'camp.sqlite3', flows: [original, record]}};
    }
    if (action === 'update_flow') {
      const record = {...JSON.parse(run('JSON.stringify(editorBase)')), ...args.flow};
      return {record, state: {dataset: 'camp.sqlite3', flows: [record]}};
    }
    return {...data, series: args.combined ? [...data.series,
      {name: 'Combined: Battery + Laptop', units: 'Wh',
        points: [['2026-10-01 00:00:00', '120', '120']]}] : data.series};
  }
});
const run = code => vm.runInContext(code, context);
run(source.slice(0, source.indexOf('\nwindow.flowResponse=')));
run(source.slice(source.indexOf('function notice('), source.indexOf('\nfunction accept(')));
run('function accept(result){if(result.state)state=result.state;return result;}');
run(source.match(/async function act\(action,args=\{\}\).*\n/)[0]);
run(source.match(/function bind\(id,event,fn\).*\n/)[0]);
run(source.slice(source.indexOf('function hint('), source.indexOf('\nfunction render(')));
run(source.slice(source.indexOf('function formData('), source.indexOf('\nfunction openPicker(')));
run(source.match(/function resetView\(\).*\n/)[0]);
const graphStart = source.indexOf("bind('graph-basis'");
const graphEnd = source.indexOf('\nlet peerCatalog=');
assert(graphStart >= 0 && graphEnd > graphStart, 'Graph handler boundaries must exist');
run(source.slice(graphStart, graphEnd));
const node = id => document.getElementById(id);
const tick = () => new Promise(resolve => setImmediate(resolve));

async function main() {
  run("state={dataset:'camp.sqlite3'};openEditor()");
  assert.equal(node('f-date').value, '2026-12-01 09:08:07');
  assert.equal(node('flow-buttons').hidden, false);
  assert.equal(node('add-flow').disabled, true);
  assert.equal(node('clear-flow').disabled, true);
  now = new Date(2026, 11, 1, 9, 10, 0);
  run('updateHint()');
  assert.equal(node('clear-flow').disabled, true, 'Elapsed time does not dirty a blank form');
  assert.equal(node('f-date').value, '2026-12-01 09:08:07');
  await run('closeEditor()');
  run('openEditor()');
  assert.equal(node('f-date').value, '2026-12-01 09:10:00', 'Reopening a pristine form gets the current time');
  node('f-name').value = 'Draft';
  node('f-date').value = '2026-11-30';
  run('stash()');
  await run('closeEditor()');
  now = new Date(2026, 11, 1, 10, 0, 1);
  run('openEditor()');
  assert.equal(node('f-date').value, '2026-11-30', 'A saved draft preserves an entered date without adding time');
  assert.equal(node('f-name').value, 'Draft');
  node('clear-flow').dispatchEvent(new Event('click'));
  await tick();
  assert.equal(node('f-date').value, '2026-12-01 10:00:01');
  assert.equal(node('clear-flow').disabled, true);
  run("editing='existing';fillForm({...blank(),from_account:'Battery',to_account:'Laptop',amount:'10',units:'Wh'})");
  assert.equal(node('flow-buttons').hidden, true);
  assert.equal(node('required-hint').textContent, 'Edits save automatically.');
  assert.equal(node('existing-actions').hidden, false);
  run("editing=null;fillForm({...blank(),from_account:'Battery',to_account:'Laptop',amount:'10',units:'Wh'})");
  assert.equal(node('flow-buttons').hidden, false);
  assert.equal(node('add-flow').disabled, false);
  assert.equal(node('clear-flow').disabled, false);
  assert.equal(node('existing-actions').hidden, true);

  run("state={dataset:'camp.sqlite3',flows:[{...blank(),date:'2026-10-01 08:07:06',flow_id:'original',from_account:'Battery',to_account:'Laptop',amount:'10',units:'Wh'}]};openEditor(state.flows[0])");
  node('copy-flow').dispatchEvent(new Event('click'));
  await tick();
  assert.equal(node('required-hint').textContent, 'Duplicate created.');
  assert.equal(node('required-hint').parentElement.className, 'sheet-footer');
  assert.equal(node('notice').hidden, true, 'Duplicate uses the existing footer, not an overlay');
  assert.equal(run('editing'), 'copy');
  assert.equal(node('f-date').value, '2026-10-01 08:07:06', 'Duplication retains the original date and time');
  node('f-notes').value = 'Edited copy';
  await run("commitField('notes')");
  assert.equal(calls.at(-1).args.flow.flow_id, 'copy', 'Subsequent edits target the duplicate');
  assert.equal(calls.at(-1).args.flow.notes, 'Edited copy');
  await run('closeEditor()');
  assert.equal(node('notice').parentElement, document.body);
  for (const [value, label] of [['Money.sqlite3', 'Money'], ['water.SQLITE3', 'water'],
    ['Energy.sqlite', 'Energy'], ['Calories.db', 'Calories'], ['Project.v2', 'Project.v2'],
    ['Internal storage/Flow/Money.sqlite3', 'Internal storage/Flow/Money']]) {
    context.filename = value;
    assert.equal(run('fileLabel(filename)'), label);
  }

  run("state={dataset:'camp.sqlite3',accounts:[{name:'Battery',units:'Wh',opening_amount:'100'},{name:'Laptop',units:'Wh',opening_amount:'20'}]};graphPairs=[['Battery','Wh'],['Laptop','Wh']];graphInitialized=true");
  node('graph-combined').checked = false;
  await run('loadGraph()');
  assert.equal(calls.at(-1).args.combined, false);
  assert.equal(document.querySelectorAll('.chart svg path').length, 2);
  node('graph-combined').checked = true;
  node('graph-combined').dispatchEvent(new Event('change'));
  await tick();
  assert.equal(calls.at(-1).args.combined, true);
  assert.equal(document.querySelectorAll('.chart svg path').length, 3);
  assert.deepEqual(Array.from(document.querySelectorAll('.legend span'), n => n.textContent),
    ['Battery', 'Laptop', 'Combined: Battery + Laptop']);
  node('graph-reset').dispatchEvent(new Event('click'));
  await tick();
  assert.equal(calls.at(-1).args.combined, true, 'Fit preserves the checkbox');
  node('graph-combined').checked = false;
  node('graph-combined').dispatchEvent(new Event('change'));
  await tick();
  assert.equal(document.querySelectorAll('.chart svg path').length, 2);
  node('graph-combined').checked = true;
  run('resetView()');
  assert.equal(node('graph-combined').checked, false, 'A new file starts unchecked');
  console.log('New-flow time, draft preservation, duplicate footer feedback, file labels and additive graph controls passed.');
}
main().catch(error => { console.error(error); process.exitCode = 1; });
