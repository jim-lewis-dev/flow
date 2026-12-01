'use strict';
// Exercise the actual Files controls and dataset IDs, including two equal display names.
const assert=require('node:assert/strict'), fs=require('node:fs'), path=require('node:path'), vm=require('node:vm');
const {parseHTML}=require('linkedom');
const root=path.join(__dirname,'../android/app/src/main/assets');
const {document}=parseHTML(fs.readFileSync(path.join(root,'index.html'),'utf8'));
const code=fs.readFileSync(path.join(root,'app.js'),'utf8');
const state={dataset:'money.sqlite3',flows:[],peer_file:{},device:{enabled:true,running:true,peers:[],files:[]}};
const calls=[];
const c=vm.createContext({document,state,fileBusy:false,
  $:id=>document.getElementById(id),el:(tag,cls,txt)=>{const e=document.createElement(tag);e.className=cls;if(txt)e.textContent=txt;return e;},
  bind:(id,event,fn)=>document.getElementById(id).addEventListener(event,fn),
  notice:()=>{},accept:()=>{},fileControls:()=>{},switchDataset:async(a,v)=>calls.push([a,v]),fileAction:async(a,v)=>{calls.push([a,v]);return {};},
  api:async(a,v)=>{calls.push([a,v]);return {};}});
const run=s=>vm.runInContext(s,c), node=id=>document.getElementById(id);
run(code.match(/const fileLabel=.*\n/)[0]);
run(code.slice(code.indexOf('let peerCatalog='),code.indexOf('function scheduleSync(')));
run(code.slice(code.indexOf('function renderFiles(){'),code.indexOf('async function switchDataset(')));
const wait=()=>new Promise(r=>setImmediate(r));
(async()=>{
  run('renderPeerFile()');
  assert.equal(node('peer-share').disabled,false);
  state.device.peers=[{peer_id:'a',name:'Desktop',address:'192.0.2.10'},
    {peer_id:'b',name:'Laptop',address:'192.0.2.11'}];
  state.device.peer_errors={a:'Open flow on Desktop to share.',b:'Laptop: Access refused. Pair these devices again.'};
  run('renderPeerDevice()');
  let devices=node('peer-devices').querySelectorAll('.peer-device');
  assert.equal(devices[0].querySelector('.peer-device-error').textContent,'Open flow on Desktop to share.');
  assert.equal(devices[1].querySelector('.peer-device-error').textContent,'Laptop: Access refused. Pair these devices again.');
  assert.doesNotMatch(node('peer-status').textContent,/Desktop|Access refused/);
  assert.match(fs.readFileSync(path.join(root,'style.css'),'utf8'),/\.peer-device-error\s*\{[^}]*display:\s*block/);
  state.device.peer_errors={b:'Open flow on Laptop to share.'};
  run('renderPeerDevice()');
  devices=node('peer-devices').querySelectorAll('.peer-device');
  assert.equal(devices[0].querySelector('.peer-device-error'),null);
  assert.equal(devices[1].querySelector('.peer-device-error').textContent,'Open flow on Laptop to share.');
  state.device.error='Cannot start the local listener.';
  run('renderPeerDevice()');
  assert.equal(node('peer-status').textContent,state.device.error);
  state.device.error='';
  state.dataset_name='money.sqlite3';state.files=[
    {name:'money.sqlite3',key:'money.sqlite3',location:'Local - on this phone'},
    {name:'money.sqlite3',key:'shared:001122/money.sqlite3',location:'Shared copy - 001122'}];
  run('renderFiles()');
  const listed=node('dataset-list').querySelectorAll('.dataset-item');
  assert.equal(listed.length,2);assert.match(listed[0].textContent,/Local/);assert.match(listed[1].textContent,/Shared copy/);
  assert.equal(node('file-name').textContent,'money');
  assert.equal(listed[0].querySelector('.file-name-line > span').textContent,'money');
  assert.equal(listed[1].querySelector('.file-name-line > span').textContent,'money');
  assert.doesNotMatch(node('dataset-list').textContent,/sqlite3/);
  listed[1].click();await wait();assert.equal(calls.at(-1)[1].name,'shared:001122/money.sqlite3');
  listed[0].click();await wait();assert.equal(calls.at(-1)[1].name,'money.sqlite3');
  state.device.files=[{dataset:'joined-id',key:'mine.sqlite3',name:'money'}];
  run("peerCatalog=[{dataset:'joined-id',name:'money.sqlite3',peer_id:'a',peer_name:'Desk'},{dataset:'different-id',name:'money.sqlite3',peer_id:'b',peer_name:'Phone'}];renderPeerCatalog()");
  assert.doesNotMatch(node('peer-catalog-list').textContent,/sqlite3/);
  assert.equal(node('peer-catalog-list').querySelectorAll('.peer-join').length,1);
  assert.match(node('peer-catalog-list').textContent,/Already shared on this phone/);
  assert.equal(node('peer-catalog-list').querySelector('input'),null);
  node('peer-catalog-list').querySelector('button').click();await wait();
  assert.equal(calls.at(-1)[0],'peer_join');
  assert.equal(calls.at(-1)[1].dataset,'different-id');assert.equal(calls.at(-1)[1].name,'money.sqlite3');
  state.peer_file={dataset:'shared'};
  run('renderPeerFile()');
  assert.equal(node('peer-conflicts'),null);
  assert.equal(node('peer-review-bar'),null);
  assert.match(node('peer-file-state').textContent,/Local edits are saved/);
  state.dataset='document:source';state.dataset_name='money.sqlite3';run('renderPeerFile()');
  assert.equal(node('peer-copy').hidden,false);assert.equal(node('peer-copy-name'),null);
  console.log('Phone sharing controls passed: same-name catalog IDs, no renaming, automatic merging, and document copy.');
})().catch(e=>{console.error(e);process.exitCode=1;});
