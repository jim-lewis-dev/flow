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
let rejectUpdate = false, cancelDate = false;
let now = new Date(2026, 11, 1, 9, 8, 7);
class Clock extends Date {
  constructor(...args) { super(...(args.length ? args : [now.getTime()])); }
  static now() { return now.getTime(); }
}
const context = vm.createContext({document, Event, console, Date: Clock, window: {},
  setTimeout: () => 1, clearTimeout() {}, connectCalendar() {},
  flowChoices: {close() {}}, experimental: {reset() {}}, bindDateInput() {},
  api: async (action, args) => {
    calls.push({action, args});
    if(action==='pick_date')return cancelDate?{canceled:true}:{date:'2026-12-04'};
    if (action === 'copy_flow') {
      const original = JSON.parse(run('JSON.stringify(state.flows[0])'));
      const record = {...original, flow_id: 'copy', date: run('localNow()')};
      return {record, state: {dataset: 'camp.sqlite3', flows: [original, record]}};
    }
    if (action === 'update_flow') {
      if(rejectUpdate)throw new Error('Amount changed on another device. Reopen the record before editing it.');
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
  assert.equal(node('f-date').value, '2026-12-01 10:00:01', 'Phone duplication uses the current date and time');
  node('f-notes').value = 'Edited copy';
  await run("commitField('notes')");
  assert.equal(calls.at(-1).args.flow.flow_id, 'copy', 'Subsequent edits target the duplicate');
  assert.equal(calls.at(-1).args.flow.notes, 'Edited copy');
  await run('closeEditor()');
  assert.equal(node('notice').parentElement, document.body);
  assert.equal(node('delete-flow').className, 'outline danger');
  run('openEditor(state.flows[0])');
  node('f-amount').value = '12';rejectUpdate=true;
  await run('closeEditor()');
  assert.equal(node('editor').open,false,'A rejected edit does not trap the user in the editor');
  assert.match(node('notice').textContent,/Amount changed/);
  assert.equal(run('state.flows[0].amount'),'10','Rejected changes do not overwrite the saved record');
  rejectUpdate=false;run('openEditor(state.flows[0])');
  await run('closeEditor()');
  assert.equal(node('editor').open,false,'Reopening clears the failed request state');
  run(source.slice(source.indexOf('// Calendar and typing share'),source.indexOf('\nfunction bindDateInput')));
  node('f-date').value='2026-12-01 9:8:7';
  let calendarChanges=0;node('f-date').addEventListener('change',()=>calendarChanges++);
  run("chooseTime($('f-date'),'2026-12-04')");
  assert.equal(node('time-hour').value,'09');
  assert.equal(node('time-minute').value,'08');
  assert.equal(node('time-second').value,'07');
  run('cancelTimePicker()');
  assert.equal(node('f-date').value,'2026-12-01 9:8:7');
  assert.equal(calendarChanges,0,'Cancel leaves the original date and time untouched');
  run("chooseTime($('f-date'),'2026-12-04')");
  node('time-hour').value='24';run('setTimePicker()');
  assert.equal(node('time-picker').open,true,'Invalid time keeps the picker open');
  node('time-hour').value='3';node('time-minute').value='2';node('time-second').value='1';
  run('setTimePicker()');
  assert.equal(node('f-date').value,'2026-12-04 03:02:01');
  assert.equal(calendarChanges,1,'Date and time commit together once');
  run("window.FlowNative={};connectCalendar('f-date','f-calendar')");
  assert.equal(node('f-calendar').type,'button');
  node('f-calendar').dispatchEvent(new Event('click'));await tick();
  assert.equal(node('time-picker').open,true,'Choosing the same native calendar date still opens time');
  assert.equal(calls.findLast(call=>call.action==='pick_date').args.date,'2026-12-04');run('cancelTimePicker()');
  cancelDate=true;node('f-calendar').dispatchEvent(new Event('click'));await tick();
  assert.equal(node('time-picker').open,false,'Canceling the native date picker leaves time closed');
  run(source.match(/const displayDate=.*\n/)[0]);
  run(source.slice(source.indexOf('let anchorClosed='),source.indexOf("\nbind('new-file-toggle'")));
  run("state.accounts=[{name:'Tank',units:'L',opening_at:'2026-12-01 00:00:00',opening_amount:null}];globalThis.anchorResults=[];openAnchor(state.accounts[0],value=>anchorResults.push(value))");
  assert.equal(node('anchor-cancel').hidden,false);
  await run('closeAnchor()');
  assert.equal(node('anchor').open,true,'Missing starting balance stays required on Done');
  assert.match(node('anchor-error').textContent,/required/);
  await run('cancelAnchor()');
  assert.equal(node('anchor').open,false);
  assert.equal(run('anchorResults.join()'),'false');
  run("state.accounts[0].opening_amount='0';openAnchor(state.accounts[0],value=>anchorResults.push(value))");
  await run('closeAnchor()');
  assert.equal(node('anchor').open,false);
  assert.equal(run('anchorResults.join()'),'false,true','A known zero is a valid starting balance');
  for (const [value, label] of [['Money.sqlite3', 'Money'], ['water.SQLITE3', 'water'],
    ['Energy.sqlite', 'Energy'], ['Calories.db', 'Calories'], ['Project.v2', 'Project.v2'],
    ['Internal storage/Flow/Money.sqlite3', 'Internal storage/Flow/Money']]) {
    context.filename = value;
    assert.equal(run('fileLabel(filename)'), label);
  }

  console.log('Mobile form dates, duplicate feedback, stale-edit exit, time picker and file labels passed.');
}
main().catch(error => { console.error(error); process.exitCode = 1; });
