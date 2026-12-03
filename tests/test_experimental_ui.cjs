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
let state = {dataset:'camp.sqlite3', accounts:[], map_positions:{}, map_layouts:{}};
const layouts = {}, captures = new Set();
node('map-canvas').getBoundingClientRect = () => ({left:0, top:0});
node('map-canvas').setPointerCapture = id => captures.add(id);
node('map-canvas').hasPointerCapture = id => captures.has(id);
node('map-canvas').releasePointerCapture = id => captures.delete(id);
let flows = ['L', 'Wh'].map((units, index) => ({flow_id:units, units,
  from_account:'Supply', to_account:'Cooking', source:'Supply', target:'Cooking',
  date:'2026-10-01 12:00:00', name:units, amount:index ? '1000' : '2',
  amount_display:index ? '1000' : '2', radius:17, status:'Complete'}));
const colors = {L:'#0072B2', Wh:'#D55E00'};
let queued = false;
const pending = [], calls = [], preferences = new Map();
function response(args) {
  const available = [...new Set(flows.map(flow => flow.units))].sort();
  const units = [...new Set(args.units === undefined ? available.slice(0,1) : args.units)].filter(unit => available.includes(unit)).sort();
  const positions = layouts[JSON.stringify(units)] || {Supply:[.2,.5], Cooking:[.8,.5]};
  const events = flows.filter(flow => units.includes(flow.units));
  return {units, positions, available_units:available, unit_colors:colors, start:'2026-10-01', end:'2026-10-01',
    nodes:events.length ? ['Supply','Cooking'].map((name, index) => ({name, x:positions[name]?.[0] ?? (index ? .8 : .2), y:positions[name]?.[1] ?? .5,
      openings:units.map(units => ({units, opening_amount:'1000'}))})) : [],
    groups:events.length ? [{date:'2026-10-01 12:00:00', flows:events}] : []};
}
async function api(action, args) {
  calls.push({action,args});
  if (action === 'view_preferences') {
    const key = JSON.stringify([args.current, args.section, args.key]);
    if ('value' in args) preferences.set(key, JSON.parse(JSON.stringify(args.value)));
    return {value:preferences.get(key) || null};
  }
  if (action === 'experimental_details') return {at:'2026-10-01 12:00:00',scope:'Shown through this step',
    balances:args.units.map(units => ({units, balance:'10', balance_display:'10', incoming_display:'2',
      outgoing_display:'1', opening_amount:'11', opening_display:'11', opening_at:'2026-10-01'}))};
  if (action === 'save_positions') {
    const key = JSON.stringify([...new Set(args.units)].sort());
    layouts[key] = {...(layouts[key] || {Supply:[.2,.5], Cooking:[.8,.5]}), ...args.positions};
    state = {...state, map_layouts:structuredClone(layouts)};
    return {positions:layouts[key], state};
  }
  const result = response(args);
  if (queued) return new Promise(resolve => pending.push(() => resolve(result)));
  return result;
}
const window = {};
const context = vm.createContext({document, window, Event, console, setTimeout, clearTimeout,
  ResizeObserver:class {observe() {}}, requestAnimationFrame:() => 1, cancelAnimationFrame() {},
  performance:{now:() => 0}});
const run = text => vm.runInContext(text, context);
const app = fs.readFileSync(path.join(assets, 'app.js'), 'utf8');
run("let pickerConfig; const $ = id => document.getElementById(id); function el(tag, cls, text) {const n=document.createElement(tag); if(cls)n.className=cls;if(text)n.textContent=text;return n;}");
run(app.slice(app.indexOf('function openPicker('), app.indexOf("bind('picker-search'")));
run(fs.readFileSync(path.join(assets, 'experimental.js'), 'utf8'));
const map = new window.FlowExperimental({api, getState:() => state, getFlows:() => flows,
  accept(result) {state = result.state;}, notice() {}, dateControl() {}, pickUnits:run('openPicker')});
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
  // Labels sit above the visible dot, independently of its enlarged touch target.
  for (const pulse of document.querySelectorAll('[data-flow]')) {
    const circle = pulse.querySelector('circle[pointer-events="none"]');
    const label = pulse.querySelector('text');
    assert.equal(Number(label.getAttribute('y')), Number(circle.getAttribute('cy')) - Number(circle.getAttribute('r')) - 4);
    assert.match(label.textContent, /(?:L|Wh)$/);
  }
  assert.equal(node('map-speed').getAttribute('min'), '-10');
  assert.equal(node('map-speed').getAttribute('max'), '10');
  assert.equal(node('map-speed').getAttribute('step'), 'any');
  map.setExpanded(true);
  assert.equal(document.body.classList.contains('map-expanded'), true);
  assert.equal(node('map-expand').getAttribute('aria-expanded'), 'true');
  map.setExpanded(false);
  assert.equal(document.body.classList.contains('map-expanded'), false);
  await map.showNode('Supply');
  assert.match(node('map-detail-body').textContent, /10 L/);
  assert.match(node('map-detail-body').textContent, /10 Wh/);
  // A drag belongs to the displayed unit set even if the next set is selected
  // before its save finishes. The stored baseline comes from that same layout.
  const supply = map.data.nodes.find(item => item.name === 'Supply');
  const start = map.project(supply);
  const target = document.querySelector('[data-account="Supply"]');
  const pointer = (id, point, targetNode = node('map-canvas')) => ({pointerId:id,
    pointerType:'touch', button:0, clientX:point.x, clientY:point.y, target:targetNode,
    preventDefault() {}});
  map.pointerDown(pointer(1, start, target));
  assert.deepEqual([...map.gesture.storedPosition], [.2,.5]);
  map.selectedUnits = new Set(['Wh']);
  map.pointerMove(pointer(1, {x:start.x + 120, y:start.y + 75}, target));
  map.pointerUp(pointer(1, {x:start.x + 120, y:start.y + 75}, target));
  await tick(); await tick();
  const move = calls.find(call => call.action === 'save_positions');
  assert.deepEqual([...move.args.units], ['L','Wh']);
  assert.deepEqual([...move.args.baseline.Supply], [.2,.5]);
  assert.notDeepEqual(layouts['["L","Wh"]'].Supply, [.2,.5]);
  assert.deepEqual([...map.data.units], ['Wh']);
  assert.deepEqual([map.data.nodes[0].x, map.data.nodes[0].y], [.2,.5]);
  map.selectedUnits = new Set(['Wh','L']);
  await map.load(true);
  assert.deepEqual([map.data.nodes[0].x, map.data.nodes[0].y], [...layouts['["L","Wh"]'].Supply]);
  // A received layout-only change invalidates the map while records stay put.
  layouts['["L","Wh"]'].Supply = [-20, 30];
  state = {...state, map_layouts:structuredClone(layouts)};
  await map.load();
  assert.deepEqual([map.data.nodes[0].x, map.data.nodes[0].y], [-20,30]);

  // Wheel zoom has no old .01..6 clamp and remains anchored at the pointer.
  const anchor = {x:145,y:180};
  map.camera = {scale:1,x:0,y:0};
  const world = map.world(anchor);
  for (const scale of [.00001, 100000]) {
    map.zoomAt(anchor, scale);
    assert.equal(map.camera.scale, scale);
    assert(Math.abs(map.world(anchor).x - world.x) < 1e-6);
    assert(Math.abs(map.world(anchor).y - world.y) < 1e-6);
  }
  const camera = {...map.camera};
  for (const scale of [0,-1,Infinity,NaN,Number.MIN_VALUE]) map.zoomAt(anchor, scale);
  assert.deepEqual({...map.camera}, camera);
  // Real two-finger gestures cross the old upper and lower limits as well.
  for (const scale of [10,.001]) {
    map.camera = {scale,x:0,y:0};
    map.pointerDown(pointer(11,{x:100,y:100}));
    map.pointerDown(pointer(12,{x:200,y:100}));
    map.pointerMove(pointer(12,{x:300,y:100}));
    assert.equal(map.camera.scale, scale * 2);
    map.pointerUp(pointer(11,{x:100,y:100}));
    map.pointerUp(pointer(12,{x:300,y:100}));
  }
  // Fit includes distant accounts rather than stopping at a minimum scale.
  map.data.nodes[0].x = -100000;
  map.data.nodes[1].x = 100000;
  map.fit();
  assert(map.camera.scale < .00001);
  for (const item of map.data.nodes) {
    const point = map.project(item);
    assert(point.x >= 0 && point.x <= map.size().width);
    assert(point.y >= 0 && point.y <= map.size().height);
  }
  node('map-units').click();
  await choose(0, false);
  await choose(1, false);
  await map.load();
  assert.deepEqual([...map.selectedUnits], []);
  assert.equal(map.groups().length, 0);
  assert.equal(node('map-unit-legend').hidden, true);
  assert.equal(node('map-play').disabled, true);

  // Reverse traverses the same groups backward without modifying their records.
  map.selectedUnits = new Set(['L','Wh']);
  await map.load(true);
  const originalGroups = map.data.groups;
  map.data.groups = [0,1,2].map(i => ({date:`2026-10-01 12:00:0${i}`, flows:originalGroups[0].flows}));
  const unchanged = JSON.stringify(map.data.groups);
  map.seek(2);
  node('map-speed').value = '-.5';
  node('map-speed').dispatchEvent(new Event('input'));
  map.play();
  map.tick(100);
  assert.equal(map.index, 2);
  assert.equal(map.progress, .95);
  map.speed = -10;
  for (let time=200;time<=1000;time+=100) map.tick(time);
  assert.equal(map.index, -1);
  assert.equal(map.playing, false);
  assert.equal(JSON.stringify(map.data.groups), unchanged);
  node('map-speed').value = '0';
  node('map-speed').dispatchEvent(new Event('input'));
  map.play();
  assert.equal(map.playing, false);
  node('map-speed').value = '.25';
  node('map-speed').dispatchEvent(new Event('input'));
  map.play(); map.tick(100);
  assert.equal(map.index, 0);
  assert.equal(map.progress, .025);
  map.pause();
  map.data.groups = originalGroups;

  // Per-file/unit-set preferences restore exact fields, camera and paused step.
  node('map-start').value = '2026-10-01 10:20:30';
  node('map-end').value = '2026-10-02 12:34:56';
  node('map-basis').value = 'Including Pending';
  map.dateEdited = true;
  map.camera = {x:-12,y:18,scale:1.75};
  map.index = 0; map.progress = .4; map.speed = -2.25;
  map.remember(); await map.flushPreferences();
  map.reset(); await map.load();
  assert.deepEqual([...map.selectedUnits], ['L','Wh']);
  assert.equal(node('map-start').value, '2026-10-01 10:20:30');
  assert.equal(node('map-end').value, '2026-10-02 12:34:56');
  assert.equal(node('map-basis').value, 'Including Pending');
  assert.equal(map.speed, -2.25);
  assert.equal(map.index, 0);
  assert.equal(map.progress, .4);
  assert.equal(map.playing, false);
  assert.equal(map.camera.scale, 1.75);
  assert.equal(map.camera.x, -12);
  assert.equal(map.camera.y, 18);
  const memory = JSON.stringify([...preferences]);
  map.selectedUnits = new Set(['Wh','L']);
  await map.restoreView([...map.selectedUnits], state.dataset);
  await map.load(true);
  assert.equal(map.camera.scale, 1.75);
  assert.equal(JSON.stringify([...preferences]), memory);
  await map.flushPreferences();

  // A slower previous selection cannot repaint the newest selection.
  queued = true;
  map.selectedUnits = new Set(['L']);
  const older = map.load(true);
  map.selectedUnits = new Set(['Wh']);
  const newer = map.load(true);
  await tick();
  pending.pop()(); await newer;
  pending.pop()(); await older;
  assert.deepEqual([...map.selectedUnits], ['Wh']);
  assert.deepEqual([...map.data.units], ['Wh']);

  // Neither a stale response nor an old picker can carry selection across files.
  node('map-units').click();
  const oldCheckbox = node('picker-options').querySelector('input');
  const stale = map.load(true);
  await tick();
  state = {...state, dataset:'another.sqlite3'};
  map.reset();
  oldCheckbox.checked = true;
  oldCheckbox.dispatchEvent(new Event('change'));
  pending.pop()(); await stale;
  assert.equal(map.selectedUnits, null);
  assert.equal(map.data, null);
  const beforeStaleSave = calls.length;
  await map.saveNode({name:'Supply',x:9,y:9}, [.2,.5], {dataset:'camp.sqlite3',units:['Wh']});
  assert.equal(calls.length, beforeStaleSave);
  queued = false;
  flows = [];
  await map.load(true);
  assert.equal(map.selectedUnits, null);
  flows = [{flow_id:'new', units:'Wh', ...{from_account:'A',to_account:'B'}}];
  await map.load(true);
  assert.deepEqual([...map.selectedUnits], ['Wh']);
  assert(calls.every(call => ['experimental','experimental_details','save_positions','view_preferences'].includes(call.action)));
  await map.flushPreferences();
  console.log('Experimental unit sets, reverse playback, view memory, labels, expansion, drag context, zoom and stale replies passed.');
})().catch(error => {console.error(error);process.exitCode=1;});
