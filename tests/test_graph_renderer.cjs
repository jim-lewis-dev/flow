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
assert(card.scale.left < 72, 'Axis gutter fits tick text plus the vertical unit label');
assert.equal(card.svg.querySelector('.graph-unit-label').textContent, 'USD');
assert.match(card.svg.querySelector('.graph-unit-label').getAttribute('transform'), /rotate\(-90\)/);
assert.equal(card.card.querySelector('h2'), null, 'Units do not consume a separate heading row');
const labels = [...card.svg.querySelectorAll('text[data-value]')];
assert(labels.length >= 7, 'A phone-height chart has useful, closely spaced y ticks');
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
renderer.setData({...data, end: '2026-12-02 09:00:25'});
card = renderer.cards[0];
size(card, 332, 300); renderer.repaint();
let xLabels = [...card.svg.querySelectorAll('text[data-time]')];
assert.equal(xLabels.length, 6, 'A narrow phone shows 5-second ticks across a 25-second view');
assert.deepEqual(xLabels.map(label => label.textContent), ['09:00:00', '09:00:05', '09:00:10', '09:00:15', '09:00:20', '09:00:25']);
for (const [index, label] of xLabels.entries()) {
  const halfWidth = label.textContent.length * Number(label.getAttribute('font-size')) * .58 / 2;
  const px = Number(label.getAttribute('x'));
  assert(px - halfWidth >= 0 && px + halfWidth <= card.scale.width, 'X labels fit inside the graph');
  if (index) {
    const previous = xLabels[index - 1];
    const previousRight = Number(previous.getAttribute('x')) + previous.textContent.length * Number(previous.getAttribute('font-size')) * .58 / 2;
    assert(px - halfWidth > previousRight, 'Neighboring time labels have a gap');
  }
}
assert.equal(card.svg.querySelectorAll('.graph-x-grid line').length, xLabels.length, 'Every time tick has a visible grid line');
renderer.setData(data);
size(card, 780, 230); renderer.setExpanded(true);
xLabels = [...card.svg.querySelectorAll('text[data-time]')];
assert.equal(xLabels.length, 7, 'Expanded landscape shows 5-second ticks without crowded labels');
for (let index = 1; index < xLabels.length; index++) {
  const gap = Number(xLabels[index].getAttribute('x')) - Number(xLabels[index - 1].getAttribute('x'));
  assert(gap >= 80, 'Expanded tick labels have comfortable spacing');
}
pointer(card, 'down', 1, 400); pointer(card, 'up', 1, 400);
const inspectedTime = card.inspectedTime;
size(card, 780, 200); renderer.resize();
assert.equal(card.cursor.getAttribute('visibility'), 'visible', 'Readout growth keeps the inspection marker visible');
assert.equal(Number(card.cursor.getAttribute('x1')), card.scale.x(inspectedTime));
assert.equal(renderer.expanded, true);
renderer.setData({...data, start: '2026-12-01 00:00:00', end: '2026-12-08 00:00:00'});
size(card, 384, 300); renderer.repaint();
xLabels = [...card.svg.querySelectorAll('text[data-time]')];
assert(xLabels.length >= 4, 'A week has several useful date labels');
assert.equal(new Set(xLabels.map(label => label.textContent)).size, xLabels.length, 'Date labels do not repeat on sub-day ticks');
assert(card.svg.querySelector('.graph-date-context').textContent.includes('2026-12-01 - 2026-12-08'));
assert.equal(Renderer.dateLabel(Date.parse('2026-12-02T00:00:00'), 30000), '00:00:00', 'Midnight is 00:00, never 24:00');
renderer.setData({...data, start: '2026-01-01 00:00:00', end: '2027-01-01 00:00:00'});
size(card, 780, 230); renderer.repaint();
xLabels = [...card.svg.querySelectorAll('text[data-time]')];
assert(xLabels.length >= 4 && xLabels.length <= 14, 'Long ranges use bounded calendar ticks');
for (const label of xLabels) assert.equal(new Date(Number(label.getAttribute('data-time'))).getDate(), 1, 'Monthly ticks align to local month boundaries');

// Each unit has its own fullscreen control; expanding one never shows the others.
renderer.setExpanded(false);
renderer.setData({...data,series:[data.series[0],{...data.series[0],name:'Water',units:'L'}]});
assert.equal(renderer.cards.length,2);
assert.equal(container.querySelectorAll('.graph-fullscreen').length,2);
for(const item of renderer.cards)size(item);
renderer.repaint();container.scrollTop=0;
const initialDates={...renderer.viewport},notifyCount=committed.length;
pointer(renderer.cards[0],'down',1,200,200);
pointer(renderer.cards[0],'move',1,202,110);
pointer(renderer.cards[0],'up',1,202,110);
assert.equal(container.scrollTop,90,'Vertical swipes scroll between complete unit charts');
assert.equal(renderer.viewport.low,initialDates.low,'Scrolling cards does not pan their dates');
assert.equal(committed.length,notifyCount,'Scrolling does not replace the remembered date view');

container.scrollTop=340;
renderer.onExpand=unit=>renderer.setExpanded(unit);
renderer.cards[1].expand.onclick();
assert.equal(renderer.expandedUnit,'L');
assert.equal(renderer.cards[0].card.hidden,true);
assert.equal(renderer.cards[1].card.hidden,false);
assert.equal(container.scrollTop,0);
assert.equal(renderer.cards[1].expand.getAttribute('aria-label'),'Exit fullscreen');
renderer.cards[1].expand.onclick();
assert.equal(renderer.cards.every(item=>!item.card.hidden),true);
assert.equal(container.scrollTop,340,'Collapse returns to the same scroll position');
renderer.destroy();
assert.equal(container.children.length, 0);
console.log('Graph coordinates, precise ticks, touch pan/pinch, anchored zoom, responsive sizing and visible-range padding passed.');
