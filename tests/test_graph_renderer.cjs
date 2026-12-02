'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {parseHTML} = require('linkedom');
const {document} = parseHTML('<html><body><div id="charts"></div></body></html>');
const root = {}, container = document.getElementById('charts');
const context = vm.createContext({window: root, document, Date, Intl, Math, Map, Set, console, setTimeout, clearTimeout});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../android/app/src/main/assets/graphs.js'), 'utf8'), context);
const Renderer = root.FlowGraphs, committed = [], interactions = [];
const renderer = new Renderer({container, onViewport: range => committed.push(range), onInteraction: active => interactions.push(active)});
const data = {
  start: '2026-12-02 09:00:00', end: '2026-12-02 09:00:30',
  series: [{name: 'Checking', units: 'USD', points: [
    ['2026-12-02 09:00:00', '232.6', '232.60'],
    ['2026-12-02 09:00:10', '233', '233.00'],
    ['2026-12-02 09:00:30', '233', '233.00']
  ]}]
};
function size(card, width = 412, height = 330) {
  card.svg.getBoundingClientRect = () => ({left: 0, top: 0, width, height});
  const captured = new Set();
  card.svg.setPointerCapture = id => captured.add(id);
  card.svg.hasPointerCapture = id => captured.has(id);
  card.svg.releasePointerCapture = id => captured.delete(id);
  return captured;
}
function pointer(card, type, id, x, y = 100) {
  card.svg['onpointer' + type]({pointerId: id, clientX: x, clientY: y, pointerType: 'touch', button: 0, preventDefault() {}});
}
renderer.setData(data);
let card = renderer.cards[0];
const capture = size(card);
renderer.repaint();
assert.equal(card.svg.getAttribute('viewBox'), '0 0 412 330', 'Plot uses the measured viewport, not a 360px letterbox');
assert(card.scale.left < 60, 'Axis gutter only consumes the measured labels');
const labels = [...card.svg.querySelectorAll('text[data-value]')];
assert(labels.length >= 3);
for (const label of labels) assert.equal(Number(label.textContent.replaceAll(',', '')), Number(label.getAttribute('data-value')), 'Tick text must equal the exact grid value');
const tick233 = labels.find(label => label.textContent === '233');
assert(tick233, 'A 233 tick is plotted at exactly 233');
assert(Math.abs(Number(tick233.getAttribute('y')) - 4 - card.scale.y(233)) < 1e-8);
assert(card.scale.y(232.6) < card.scale.bottom && card.scale.y(233) > card.scale.top, 'Ten percent margin encloses both real values');
assert(card.svg.textContent.includes('09:00:30'), 'Second-level windows label seconds');
assert(!labels.some(label => Number(label.getAttribute('data-value')) === 0), 'Distant zero does not force the range');
const center = (card.scale.left + card.scale.right) / 2;
pointer(card, 'down', 1, center);
pointer(card, 'up', 1, center);
assert(card.readout.textContent.includes('233.00 USD'), 'Tap reads the correct carried-in balance at the coordinate');
assert.equal(committed.length, 0, 'Inspection does not change the date window');
assert.deepEqual(interactions, [true, false], 'A tap brackets background request deferral');

const svg = card.svg, initial = {...renderer.viewport};
pointer(card, 'down', 1, center);
pointer(card, 'move', 1, center + 70);
assert(renderer.viewport.low < initial.low, 'One-finger drag moves the view continuously before release');
assert.equal(card.svg, svg, 'Dragging preserves the SVG and its pointer capture');
assert(capture.has(1));
assert.equal(committed.length, 0);
pointer(card, 'up', 1, center + 70);
assert.equal(committed.length, 1);
assert(committed[0].start < data.start, 'Panning can move beyond the originally loaded interval');
assert(!capture.has(1));

renderer.setData(data);
card = renderer.cards[0]; size(card); renderer.repaint();
const before = renderer.viewport.high - renderer.viewport.low;
pointer(card, 'down', 1, center, 70);
pointer(card, 'down', 2, center, 170);
pointer(card, 'move', 1, center, 20);
pointer(card, 'move', 2, center, 220);
assert(Math.abs(renderer.viewport.high - renderer.viewport.low - before / 2) < 1, 'Vertical finger separation zooms too, using 2D pinch distance');
assert(Math.abs((renderer.viewport.high + renderer.viewport.low) / 2 - (initial.high + initial.low) / 2) < 1, 'Pinch keeps the touched midpoint anchored');
const pinchSpan = renderer.viewport.high - renderer.viewport.low;
pointer(card, 'up', 2, center, 220);
pointer(card, 'move', 1, center + 20, 20);
assert.equal(renderer.viewport.high - renderer.viewport.low, pinchSpan, 'Lifting one finger continues as a drag without a jump in scale');
pointer(card, 'up', 1, center + 20, 20);
assert.equal(committed.length, 2, 'One settled gesture produces one data request');
assert.deepEqual(interactions.slice(-2), [true, false], 'Pinch-to-drag remains one interaction until all fingers lift');

renderer.setData(data); size(card); renderer.repaint();
pointer(card, 'down', 1, center);
pointer(card, 'move', 1, center + 30);
const activeViewport = {...renderer.viewport};
renderer.setData({...data, end: '2026-12-02 09:00:40'}, {reset: true});
assert.equal(card.svg, svg, 'Background data does not remove a captured SVG');
assert.equal(renderer.viewport.low, activeViewport.low, 'Background response cannot reset an active gesture');
pointer(card, 'up', 1, center + 30);
assert.equal(renderer.viewport.low, activeViewport.low, 'Queued response preserves the completed gesture range');

renderer.setData(data);
const five = ['Checking', 'Savings', 'Cash', 'Amex', 'Reserve'].map(name => [name, 'USD']);
renderer.setData({...data,series:five.map(([name,units])=>({...data.series[0],name,units}))});
card=renderer.cards[0];size(card,800,260);renderer.repaint();
pointer(card,'down',1,400);pointer(card,'up',1,400);
assert.equal(card.readout.querySelectorAll('.chart-readout-values>span').length,5,'All selected values wrap compactly instead of forcing a line each');
assert.equal(card.readout.querySelectorAll('br').length,0);
assert.equal(new Set(five.map(pair => Renderer.colorForPair(...pair, five))).size, 5, 'Five selected accounts have distinct colors');
assert.equal(Renderer.colorForPair(...five[0], five), Renderer.colorForPair(...five[0], [...five].reverse()), 'Selection order does not change colors');
const carryData = {start: data.start, end: data.end, series: [{name: 'A', units: 'L', points: [
  ['2026-12-02 09:00:00', '1000', '1000'], ['2026-12-02 09:00:05', '20', '20'], ['2026-12-02 09:00:30', '21', '21']]}]};
renderer.setData(carryData);
renderer.changeViewport(Date.parse('2026-12-02T09:00:10'), Date.parse('2026-12-02T09:00:25'));
card = renderer.cards[0]; size(card); renderer.repaint();
assert(card.scale.y(20) > card.scale.top && card.scale.y(20) < card.scale.bottom, 'Carried-in step balance is included in the visible Y scale');
assert(card.scale.y(1000) < card.scale.top, 'An old off-screen extreme does not waste visible vertical space');
const futurePath = card.svg.querySelector('path').getAttribute('d');
assert(!futurePath.endsWith('H' + card.scale.right), 'A future endpoint must not extend backward over the viewport');
const preciseData = {start: data.start, end: data.end, series: [{name: 'Precise', units: 'L', points: [
  ['2026-12-02 09:00:00', '0.00001234', '0.0000'], ['2026-12-02 09:00:30', '0.00001234', '0.0000']]}]};
renderer.setData(preciseData); card = renderer.cards[0]; size(card); renderer.repaint();
pointer(card, 'down', 1, 200); pointer(card, 'up', 1, 200);
assert(card.readout.textContent.includes('0.00001234 L'), 'Inspection retains precision beyond the formatted unit decimals');
renderer.setData({...data,series:[
  {...data.series[0],name:'Combined: Reserve',combined:false},
  {...data.series[0],name:'Combined: Checking + Reserve',combined:true}
]});
card=renderer.cards[0];size(card);renderer.repaint();
assert.equal(card.svg.querySelector('[data-series="Combined: Reserve"]').getAttribute('stroke-dasharray'),null,'An account name cannot turn its line into an aggregate');
assert.equal(card.svg.querySelector('[data-series="Combined: Checking + Reserve"]').getAttribute('stroke-dasharray'),'7 4');
renderer.setExpanded(true);
assert.equal(renderer.expanded, true);
renderer.destroy();
assert.equal(container.children.length, 0);
console.log('Graph coordinates, precise ticks, touch pan/pinch, anchored zoom, responsive sizing and visible-range padding passed.');
