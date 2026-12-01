'use strict';
// Exercise the shipped unit picker and animation together, including late replies.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {parseHTML} = require('linkedom');
const assets = path.join(__dirname, '../android/app/src/main/assets');
const {document, Event} = parseHTML(fs.readFileSync(path.join(assets, 'index.html'), 'utf8'));
for (const dialog of document.querySelectorAll('dialog')) {
  dialog.showModal = () => {dialog.open = true;};
  dialog.close = () => {dialog.open = false;};
}
for (const select of document.querySelectorAll('select')) {
  let value = select.querySelector('option')?.textContent || '';
  Object.defineProperty(select, 'value', {get: () => value, set: next => {value = next;}});
}
const node = id => document.getElementById(id);
let state = {dataset:'camp.sqlite3', accounts:[], map_positions:{}};
let flows = ['L', 'Wh'].map((units, index) => ({flow_id:units, units,
  from_account:'Supply', to_account:'Cooking', source:'Supply', target:'Cooking',
  date:'2026-10-01 12:00:00', name:units, amount:index ? '1000' : '2',
  amount_display:index ? '1000' : '2', radius:17, status:'Complete'}));
const colors = {L:'#0072B2', Wh:'#D55E00'};
let queued = false;
const pending = [], calls = [];
function response(args) {
  const available = [...new Set(flows.map(flow => flow.units))].sort();
  const units = (args.units === undefined ? available.slice(0,1) : args.units).filter(unit => available.includes(unit));
  const events = flows.filter(flow => units.includes(flow.units));
  return {units, available_units:available, unit_colors:colors, start:'2026-10-01', end:'2026-10-01',
    nodes:events.length ? ['Supply','Cooking'].map((name, index) => ({name, x:index ? .8 : .2, y:.5,
      openings:units.map(units => ({units, opening_amount:'1000'}))})) : [],
    groups:events.length ? [{date:'2026-10-01 12:00:00', flows:events}] : []};
}
async function api(action, args) {
  calls.push({action,args});
  if (action === 'experimental_details') return {at:'2026-10-01 12:00:00',scope:'Shown through this step',
    balances:args.units.map(units => ({units, balance:'10', balance_display:'10', incoming_display:'2',
      outgoing_display:'1', opening_amount:'11', opening_display:'11', opening_at:'2026-10-01'}))};
  const result = response(args);
  if (queued) return new Promise(resolve => pending.push(() => resolve(result)));
  return result;
}
const window = {};
const context = vm.createContext({document, window, Event, console,
  ResizeObserver:class {observe() {}}, requestAnimationFrame:() => 1, cancelAnimationFrame() {},
  performance:{now:() => 0}});
const run = text => vm.runInContext(text, context);
const app = fs.readFileSync(path.join(assets, 'app.js'), 'utf8');
run("let pickerConfig; const $ = id => document.getElementById(id); function el(tag, cls, text) {const n=document.createElement(tag); if(cls)n.className=cls;if(text)n.textContent=text;return n;}");
run(app.slice(app.indexOf('function openPicker('), app.indexOf("bind('picker-search'")));
run(fs.readFileSync(path.join(assets, 'experimental.js'), 'utf8'));
const map = new window.FlowExperimental({api, getState:() => state, getFlows:() => flows,
  accept() {}, notice() {}, dateControl() {}, pickUnits:run('openPicker')});
const tick = () => new Promise(resolve => setImmediate(resolve));
async function choose(index, checked) {
  const input = node('picker-options').querySelectorAll('input')[index];
  input.checked = checked;
  input.dispatchEvent(new Event('change'));
  await tick();
}
(async () => {
  map.active = true;
  await map.load();
  assert.deepEqual([...map.selectedUnits], ['L']);
  node('map-units').click();
  assert.equal(node('picker').open, true);
  assert.equal(node('picker-options').querySelectorAll('input').length, 2);
  await choose(1, true);
  assert.deepEqual([...map.selectedUnits], ['L','Wh']);
  assert.equal(node('map-units').textContent, '2 selected');
  assert.equal(node('map-unit-legend').children.length, 2);
  map.seek(0);
  const water = document.querySelector('[data-flow="L"] circle[pointer-events="none"]');
  const energy = document.querySelector('[data-flow="Wh"] circle[pointer-events="none"]');
  assert.equal(water.getAttribute('fill'), colors.L);
  assert.equal(energy.getAttribute('fill'), colors.Wh);
  assert.notEqual(water.getAttribute('cy'), energy.getAttribute('cy'));
  await map.showNode('Supply');
  assert.match(node('map-detail-body').textContent, /10 L/);
  assert.match(node('map-detail-body').textContent, /10 Wh/);
  await choose(0, false);
  await choose(1, false);
  await map.load();
  assert.deepEqual([...map.selectedUnits], []);
  assert.equal(map.groups().length, 0);
  assert.equal(node('map-unit-legend').hidden, true);
  assert.equal(node('map-play').disabled, true);

  // A slower previous selection cannot repaint the newest selection.
  queued = true;
  map.selectedUnits = new Set(['L']);
  const older = map.load(true);
  map.selectedUnits = new Set(['Wh']);
  const newer = map.load(true);
  pending.pop()(); await newer;
  pending.pop()(); await older;
  assert.deepEqual([...map.selectedUnits], ['Wh']);
  assert.deepEqual([...map.data.units], ['Wh']);

  // Neither a stale response nor an old picker can carry selection across files.
  node('map-units').click();
  const oldCheckbox = node('picker-options').querySelector('input');
  const stale = map.load(true);
  state = {...state, dataset:'another.sqlite3'};
  map.reset();
  oldCheckbox.checked = true;
  oldCheckbox.dispatchEvent(new Event('change'));
  pending.pop()(); await stale;
  assert.equal(map.selectedUnits, null);
  assert.equal(map.data, null);
  queued = false;
  flows = [];
  await map.load(true);
  assert.equal(map.selectedUnits, null);
  flows = [{flow_id:'new', units:'Wh', ...{from_account:'A',to_account:'B'}}];
  await map.load(true);
  assert.deepEqual([...map.selectedUnits], ['Wh']);
  assert(calls.every(call => ['experimental','experimental_details'].includes(call.action)));
  console.log('Experimental multi-unit picker, colored pulses, separate totals, empty selections and stale replies passed.');
})().catch(error => {console.error(error);process.exitCode=1;});
