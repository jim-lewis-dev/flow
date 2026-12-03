'use strict';
// Exercise the shipped controls with delayed bridge replies and phone-local views.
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
const calls = [], renders = [], normalization = new Map(), pendingGraphs = [], preferences = new Map(), anchorPrompts = [];
let picker, delayGraphs = false, rejectGraph = '', anchorResult = false;
const defaultStart = '2026-12-01 10:11:12';
const original = {dataset: 'Money.sqlite3', graph_selection: null,
  accounts: ['Checking', 'Savings', 'Cash', 'Amex', 'Reserve'].map(name => ({name,units:'USD',opening_amount:'100'}))};
let current = structuredClone(original);
class Chart {
  static colorForPair() {return '#26735e';}
  constructor(config) {this.config = config; Chart.last = this;}
  setData(data) {renders.push(data);}
  setExpanded(value) {this.expanded = value;}
  resize() {}
  destroy() {}
}
const graphResult = args => ({start:args.fit?'2026-12-02 09:00:00':args.start||defaultStart,
  end:args.fit?'2026-12-02 09:00:30':args.end||'2026-12-02 12:00:00',
  series:args.pairs.map(([name,units])=>({name,units,points:[]}))});
const context = vm.createContext({document, Event, console, window:{FlowGraphs:Chart},setTimeout,clearTimeout,connectCalendar(){},
  openPicker(title,values,selection,onChange){picker={title,values,selection,onChange};},
  openAnchor(account,done){anchorPrompts.push([account.name,account.units]);if(anchorResult)account.opening_amount='0';done(anchorResult);},
  api:async(action,args)=>{
    calls.push({action,args:structuredClone(args)});
    if(action==='normalize_input')return normalization.has(args.value)?await normalization.get(args.value).promise:{value:args.value};
    if(action==='graph_selection'){current.graph_selection=args.pairs;return {pairs:args.pairs};}
    if(action==='view_preferences'){
      const key=JSON.stringify([args.current,args.section,args.key]);
      if(args.value)preferences.set(key,structuredClone(args.value));
      return {value:structuredClone(preferences.get(key)||null)};
    }
    if(action==='graph'){
      if(rejectGraph){const message=rejectGraph;rejectGraph='';throw new Error(message);}
      if(delayGraphs)return await new Promise(resolve=>pendingGraphs.push({args,resolve}));
      return graphResult(args);
    }
    throw new Error(action);
  }});
const run=code=>vm.runInContext(code,context);
run(source.slice(0,source.indexOf('\nwindow.flowResponse=')));
run(source.match(/function bind\(id,event,fn\).*\n/)[0]);
run(source.match(/function setError\(id,message\).*\n/)[0]);
const start=source.indexOf('// Graph views belong');
run(source.slice(start,source.indexOf('\nlet peerCatalog=',start)));
const node=id=>document.getElementById(id),tick=()=>new Promise(resolve=>setImmediate(resolve));
const setState=value=>{context.value=value;run('state=value');};
const change=(id,value)=>{node(id).value=value;node(id).dispatchEvent(new Event('input'));node(id).dispatchEvent(new Event('change'));};
const hold=value=>{let resolve;const promise=new Promise(r=>resolve=r);normalization.set(value,{promise,resolve});return resolve;};
const lastGraph=()=>calls.filter(c=>c.action==='graph').at(-1);
const choose=async values=>{node('graph-select').click();picker.selection.clear();for(const value of values)picker.selection.add(value);picker.onChange();await tick();};
async function main(){
  setState(current);await run('loadGraph()');
  assert.equal(calls.length,0,'A new file never silently selects the first account');
  await choose(['Checking (USD)','Savings (USD)','Cash (USD)','Amex (USD)','Reserve (USD)']);
  assert.equal(document.querySelectorAll('.graph-pair').length,5);
  assert.equal(node('graph-start').value,defaultStart);assert.equal(node('graph-end').value,'Present');
  assert.equal(node('graph-combined').parentElement.textContent,'Show combined balances per unit');
  node('graph-combined').checked=true;node('graph-combined').dispatchEvent(new Event('change'));
  node('graph-basis').value='Including Pending';node('graph-basis').dispatchEvent(new Event('change'));await tick();
  assert.equal(lastGraph().args.combined,true);
  node('graph-reset').click();await tick();
  assert.equal(node('graph-start').value,'2026-12-02 09:00:00');assert.equal(node('graph-end').value,'2026-12-02 09:00:30');
  assert([...preferences.values()].every(value=>!Object.hasOwn(value,'fit')),'Only explicit bounds and settings are remembered');
  Chart.last.config.onExpand('USD');assert(document.body.classList.contains('graph-expanded'));assert.equal(Chart.last.expanded,'USD');
  Chart.last.config.onExpand(null);assert(!document.body.classList.contains('graph-expanded'));
  assert.equal(document.querySelector('#graphs>.section-heading').textContent,'GraphsFit');

  // Concurrent normalization must retain both independent field edits.
  const from='2026-12-01 11:12:13',to='2026-12-02 11:12:14';
  const fromDone=hold(from),toDone=hold(to);change('graph-start',from);change('graph-end',to);
  toDone({value:to});await tick();fromDone({value:from});await tick();
  assert.equal(node('graph-start').value,from);assert.equal(node('graph-end').value,to);
  change('graph-end','Present');await tick();assert.equal(lastGraph().args.end,undefined);
  node('graph-start').value='2026-12-';node('graph-start').dispatchEvent(new Event('input'));
  await run('loadGraph()');assert.equal(node('graph-start').value,'2026-12-');
  node('graph-reset').click();await tick();

  // A gesture is the current date range, including after process restart.
  Chart.last.config.onViewport({start:from,end:to});await tick();
  run('resetGraphs()');setState(current);await run('loadGraph()');
  assert.equal(node('graph-start').value,from);assert.equal(node('graph-end').value,to);
  assert.equal(node('graph-basis').value,'Including Pending');assert.equal(node('graph-combined').checked,true);
  // The set, not its order, identifies the saved view.
  await choose(['Reserve (USD)','Amex (USD)','Cash (USD)','Savings (USD)','Checking (USD)']);
  assert.equal(node('graph-start').value,from);
  await choose(['Cash (USD)']);assert.equal(node('graph-start').value,defaultStart);assert.equal(node('graph-combined').checked,false);
  await choose(['Checking (USD)','Savings (USD)','Cash (USD)','Amex (USD)','Reserve (USD)']);assert.equal(node('graph-start').value,from);

  // Stale file responses cannot repaint the active file.
  delayGraphs=true;const old=run('loadGraph()');await tick();
  run('resetGraphs()');current={...current,dataset:'Other.sqlite3',graph_selection:[['Cash','USD']]};setState(current);
  const fresh=run('loadGraph()');await tick();
  pendingGraphs[1].resolve(graphResult(pendingGraphs[1].args));await fresh;
  const before=renders.length;pendingGraphs[0].resolve(graphResult(pendingGraphs[0].args));await old;
  assert.equal(renders.length,before);assert.equal(node('graph-start').value,defaultStart,'Other files keep separate views');delayGraphs=false;
  delayGraphs=true;const background=run('loadGraph()');await tick();
  Chart.last.config.onInteraction(true);const rendersBefore=renders.length;
  pendingGraphs[2].resolve(graphResult(pendingGraphs[2].args));await background;assert.equal(renders.length,rendersBefore);
  const count=calls.length;await run('loadGraph()');assert.equal(calls.length,count);
  delayGraphs=false;Chart.last.config.onInteraction(false);await tick();
  assert.equal(lastGraph().action,'graph');
  rejectGraph='The selected balance basis is unavailable.';node('graph-basis').value='Confirmed';node('graph-basis').dispatchEvent(new Event('change'));await tick();
  assert.equal(run('graphData'),null);assert.equal(node('graph-error').textContent,rejectGraph||'The selected balance basis is unavailable.');await run('loadGraph()');

  // Missing anchors are prompted only after choosing the selection; cancel
  // leaves the balance unknown. Saving an explicit zero is valid.
  current.accounts.push({name:'Water',units:'L',opening_amount:null});setState(current);
  await choose(['Water (L)']);assert.deepEqual(anchorPrompts.at(-1),['Water','L']);assert.equal(current.accounts.at(-1).opening_amount,null);
  anchorResult=true;await choose(['Water (L)']);assert.equal(current.accounts.at(-1).opening_amount,'0');
  await choose([]);run('resetGraphs()');setState(current);const prior=calls.length;await run('loadGraph()');assert.equal(calls.length,prior);
  assert.equal(calls.filter(c=>c.action==='save_graph_start').length,0,'Phone views never write shared graph preferences');
  console.log('Phone graph view memory, exact selection keys, stale replies, fullscreen controls and missing anchors passed.');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
