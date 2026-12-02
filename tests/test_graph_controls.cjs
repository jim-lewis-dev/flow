'use strict';
// Run the shipped graph controls with delayed bridge replies, as on a phone.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {parseHTML} = require('linkedom');
const assets = path.join(__dirname, '../android/app/src/main/assets');
const {document, Event} = parseHTML(fs.readFileSync(path.join(assets, 'index.html'), 'utf8'));
for (const select of document.querySelectorAll('select')) {
  let value = select.querySelector('option[selected],option')?.textContent || '';
  Object.defineProperty(select, 'value', {get: () => value, set: next => {value = next;}});
}
const source = fs.readFileSync(path.join(assets, 'app.js'), 'utf8');
const calls = [], renders = [], normalization = new Map(), pendingGraphs = [];
let picker, delayGraphs = false, rejectGraph = '', saved = '2026-12-01 10:11:12';
const original = {
  dataset: 'Money.sqlite3', graph_selection: null,
  accounts: ['Checking', 'Savings', 'Cash', 'Amex', 'Reserve'].map(name => ({name,units:'USD',opening_amount:'100'}))
};
let current = structuredClone(original);
class Chart {
  static colorForPair() {return '#26735e';}
  constructor(config) {this.config = config; Chart.last = this;}
  setData(data) {renders.push(data);}
  setExpanded(value) {this.expanded = value;}
  resize() {}
  destroy() {}
}
const graphResult = args => ({
  start: args.fit ? '2026-12-02 09:00:00' : args.start || saved,
  end: args.fit ? '2026-12-02 09:00:30' : args.end || '2026-12-02 12:00:00',
  saved_start: saved,
  series: args.pairs.map(([name,units]) => ({name,units,points:[]}))
});
const context = vm.createContext({document, Event, console, window: {FlowGraphs: Chart},
  setTimeout, clearTimeout, connectCalendar() {},
  openPicker(title, values, selection, onChange) {picker = {title,values,selection,onChange};},
  api: async (action, args) => {
    calls.push({action,args:structuredClone(args)});
    if (action === 'normalize_input') {
      if (normalization.has(args.value)) return await normalization.get(args.value).promise;
      return {value:args.value};
    }
    if (action === 'save_graph_start') {saved=args.start;return {saved_start:saved};}
    if (action === 'graph_selection') {current.graph_selection=args.pairs;return {pairs:args.pairs};}
    if (action === 'graph') {
      if (rejectGraph) {const message=rejectGraph;rejectGraph='';throw new Error(message);}
      if (delayGraphs) return await new Promise(resolve=>pendingGraphs.push({args,resolve}));
      return graphResult(args);
    }
    throw new Error(action);
  }
});
const run = code => vm.runInContext(code, context);
run(source.slice(0, source.indexOf('\nwindow.flowResponse=')));
run(source.match(/function bind\(id,event,fn\).*\n/)[0]);
run(source.match(/function setError\(id,message\).*\n/)[0]);
run('function accept(result){if(result.state)state=result.state;loadGraph();return result;}');
const start=source.indexOf('// A graph\'s date preference');
run(source.slice(start,source.indexOf('\nlet peerCatalog=',start)));
const node=id=>document.getElementById(id);
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const setState = value => {context.value=value;run('state=value');};
const change = (id,value) => {node(id).value=value;node(id).dispatchEvent(new Event('input'));node(id).dispatchEvent(new Event('change'));};
const hold = value => {let resolve;const promise=new Promise(r=>resolve=r);normalization.set(value,{promise,resolve});return resolve;};
async function main(){
  setState(current);
  await run('loadGraph()');
  assert.equal(calls.length,0,'A new file never silently selects the first account');
  assert.match(node('charts').textContent,/Select accounts/);
  node('graph-select').click();
  assert.equal(picker.title,'Accounts and units');
  assert.equal(picker.values[0],'Checking (USD)');
  for(const value of picker.values)picker.selection.add(value);
  picker.onChange();await tick();
  assert.equal(document.querySelectorAll('.graph-pair').length,5);
  assert.equal(node('graph-selected').textContent,'Checking (USD)Savings (USD)Cash (USD)Amex (USD)Reserve (USD)');
  assert.equal(calls.find(c=>c.action==='graph_selection').args.current,'Money.sqlite3');
  assert.equal(node('graph-start').value,saved);
  assert.equal(node('graph-end').value,'Present');
  assert.equal(node('graph-combined').parentElement.textContent,'Show combined balances per unit');

  node('graph-combined').checked=true;node('graph-combined').dispatchEvent(new Event('change'));await tick();
  assert.equal(calls.at(-1).args.combined,true);
  node('graph-reset').click();await tick();
  assert.equal(node('graph-start').value,'2026-12-02 09:00:00');
  assert.equal(node('graph-end').value,'2026-12-02 09:00:30');
  assert.equal(calls.filter(c=>c.action==='save_graph_start').length,0,'Fit never writes the remembered start');
  assert.equal(saved,'2026-12-01 10:11:12');
  node('graph-expand').click();
  assert(document.body.classList.contains('graph-expanded'));
  assert.equal(node('graph-expand').getAttribute('aria-label'),'Exit fullscreen');
  assert(node('graph-stage').contains(node('graph-expand')),'Fullscreen control stays on the graph');
  assert.equal(document.querySelector('#graphs>.section-heading').textContent,'GraphsFit');
  node('graph-expand').click();assert(!document.body.classList.contains('graph-expanded'));

  // Normalize two fields concurrently; typing the second must not discard the first.
  const from='2026-12-01 11:12:13',to='2026-12-02 11:12:14';
  const fromDone=hold(from),toDone=hold(to);
  change('graph-start',from);change('graph-end',to);
  toDone({value:to});await tick();fromDone({value:from});await tick();await tick();
  assert.equal(saved,from);
  assert.equal(node('graph-start').value,from);
  assert.equal(node('graph-end').value,to);
  assert.equal(calls.filter(c=>c.action==='save_graph_start').length,1);
  change('graph-end','Present');await tick();
  assert.equal(node('graph-end').value,'Present');
  assert.equal(calls.at(-1).args.end,undefined);

  // Refreshes must not overwrite an unfinished date, even when focus has moved.
  node('graph-start').value='2026-12-';node('graph-start').dispatchEvent(new Event('input'));
  await run('loadGraph()');assert.equal(node('graph-start').value,'2026-12-');
  node('graph-reset').click();await tick();
  assert.equal(node('graph-start').value,'2026-12-02 09:00:00');

  // Old file/selection replies cannot redraw the current plot.
  delayGraphs=true;const old=run('loadGraph()');
  run('resetGraphs()');current={...current,dataset:'Other.sqlite3',graph_selection:[['Cash','USD']]};setState(current);
  const fresh=run('loadGraph()');
  pendingGraphs[1].resolve(graphResult(pendingGraphs[1].args));await fresh;
  const before=renders.length;
  pendingGraphs[0].resolve(graphResult(pendingGraphs[0].args));await old;
  assert.equal(renders.length,before);
  assert.equal(document.querySelectorAll('.graph-pair').length,1);
  delayGraphs=false;

  // In-flight refreshes are invalidated when touching a chart. A tap still
  // resumes a deferred refresh; a completed drag loads its explicit range.
  delayGraphs=true;const background=run('loadGraph()');
  Chart.last.config.onInteraction(true);const rendersBefore=renders.length;
  pendingGraphs[2].resolve(graphResult(pendingGraphs[2].args));await background;
  assert.equal(renders.length,rendersBefore);
  const count=calls.length;await run('loadGraph()');assert.equal(calls.length,count);
  delayGraphs=false;Chart.last.config.onInteraction(false);await tick();assert.equal(calls.at(-1).action,'graph');
  Chart.last.config.onInteraction(true);Chart.last.config.onInteraction(false);
  Chart.last.config.onViewport({start:'2026-12-02 09:00:04',end:'2026-12-02 09:00:09'});await tick();
  assert.equal(calls.at(-1).args.start,'2026-12-02 09:00:04');
  assert.equal(calls.filter(c=>c.action==='save_graph_start').length,1,'Pan does not save a preference');

  // A failed selection change must never label an old plot as the new set.
  rejectGraph='Checking needs a starting balance.';
  node('graph-select').click();picker.selection.add('Checking (USD)');picker.onChange();await tick();
  assert.equal(run('graphData'),null);assert.equal(run('graphChart'),null);
  assert.equal(node('graph-error').textContent,'Checking needs a starting balance.');
  await run('loadGraph()');assert(run('graphData'));
  rejectGraph='The selected balance basis is unavailable.';
  node('graph-basis').value='Including Pending';node('graph-basis').dispatchEvent(new Event('change'));await tick();
  assert.equal(run('graphData'),null);assert.equal(run('graphChart'),null);
  await run('loadGraph()');

  // Explicitly clearing all accounts persists, and reopening honors that.
  node('graph-select').click();picker.selection.clear();picker.onChange();await tick();
  assert.equal(current.graph_selection.length,0);
  run('resetGraphs()');setState(current);const prior=calls.length;await run('loadGraph()');
  assert.equal(calls.length,prior);
  assert.equal(node('graph-expand').disabled,true);
  console.log('Graph selection, date preferences, Fit, concurrent edits and stale refresh tests passed.');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
