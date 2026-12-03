'use strict';
const $ = id => document.getElementById(id);
const el = (tag, cls, text) => { const n=document.createElement(tag); if(cls)n.className=cls; if(text!==undefined)n.textContent=text; return n; };
function uiIcon(path, cls='', label='') {
  const n=document.createElementNS('http://www.w3.org/2000/svg','svg');
  for(const [key,value] of Object.entries({class:'ui-icon '+cls,viewBox:'0 0 24 24',fill:'none',stroke:'currentColor','stroke-width':1.8,'stroke-linecap':'round','stroke-linejoin':'round',focusable:'false',...(label?{role:'img','aria-label':label}:{'aria-hidden':'true'})}))n.setAttribute(key,value);
  const p=document.createElementNS('http://www.w3.org/2000/svg','path');p.setAttribute('d',path);n.append(p);return n;
}
const fields=['date','name','from_account','to_account','amount','units','status','category','tags','notes'];
const required=[['date','Date'],['to_account','To'],['from_account','From'],['amount','Amount'],['units','Units']];
const filterDefs=[['from_account','From','accounts'],['to_account','To','accounts'],['units','Units','units'],['status','Status','statuses'],['category','Categories','categories'],['tags','Tags','tags']];
const filters=Object.fromEntries(filterDefs.map(([k])=>[k,new Set()]));
let state=null, page='flows', editing=null, draft=null, formTail=Promise.resolve(true), submitted='', pickerConfig=null, anchorRecord=null, adding=false, formGeneration=0, fileBusy=false;
let editorBase=null, anchorBase=null, flowRevision=null, anchorRevision=null, draftDefaults=null;
// Refresh tokens only for values the form actually redisplayed. Each editable
// field retains its own revision while a local change is pending.
function advanceRevision(previous,next,shown,all=false){
  if(all)return next?{...next}:null;
  if(!previous||!next||previous.dataset!==next.dataset||previous.row!==next.row||previous.__row__!==next.__row__)return previous;
  const copy={...previous};
  for(const f of shown){if(Object.prototype.hasOwnProperty.call(next,f))copy[f]=next[f];else delete copy[f];}
  return copy;
}
let deletingFile=null;
const queuedFlowFields=new Map(), queuedAnchorFields=new Map();
let syncBusy=false, syncPaused=false, syncTimer=null, syncAgain=false;
const writeActions=new Set(['add_flow','update_flow','copy_flow','delete_flow','save_anchor','save_positions','save_graph_start','undo','redo']);
let graphPairs=[], graphInitialized=false, graphGeneration=0, graphData=null, graphChart=null, graphDataKey=null;
let graphView={start:null,end:null,fit:false}, graphExpanded=false, graphSelectionTail=Promise.resolve(), graphDateGeneration=0;
const graphDateDirty=new Set(), graphDateVersions=new Map();
let graphInteracting=false, graphReload=false;
const pending=new Map(), session=String(Date.now())+'-'+Math.random(); let sequence=0, noticeTimer;
const localNow=()=>{ const d=new Date(); return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')} ${String(d.getHours()).padStart(2,'0')}:${String(d.getMinutes()).padStart(2,'0')}:${String(d.getSeconds()).padStart(2,'0')}`; };
const blank=()=>({date:localNow(),name:'',from_account:'',to_account:'',amount:'',units:'USD',status:'Complete',category:'Uncategorized',tags:[],notes:''});
function newDraft(){draftDefaults=blank();return {...draftDefaults,tags:[]};}
function draftChanged(data){const defaults=draftDefaults||blank();return fields.some(f=>JSON.stringify(data[f])!==JSON.stringify(defaults[f]));}
const fileLabel=name=>String(name||'').replace(/\.(sqlite3|sqlite|db)$/i,'');

window.flowResponse=(id,response)=>{ const p=pending.get(id); if(!p){if(response.ok&&response.result?.state)accept(response.result);else if(!response.ok)notice(response.error,true);return;} pending.delete(id); if(response.ok)p.resolve(response.result);else p.reject(new Error(response.error||'The operation could not be completed.')); };
function api(action,args={}) {
  const payload=JSON.stringify({action,args}), deviceEpoch=peerDeviceEpoch;
  let response;
  if(window.FlowNative) response=new Promise((resolve,reject)=>{const id=session+'-'+String(++sequence);pending.set(id,{resolve,reject});window.FlowNative.request(id,payload);});
  // Development harness only; the Android host always uses the local bridge.
  else response=fetch('/rpc',{method:'POST',headers:{'Content-Type':'application/json'},body:payload}).then(r=>r.json()).then(r=>{if(!r.ok)throw new Error(r.error);return r.result;});
  return response.then(result=>{
    // A poll started before Forget must not restore the forgotten row or its error.
    if(result&&deviceEpoch!==peerDeviceEpoch&&state?.device){
      if(result.device)result.device=state.device;
      if(result.state?.device)result.state.device=state.device;
    }
    if(writeActions.has(action))scheduleSync(0);return result;
  });
}
function notice(message,error=false){clearTimeout(noticeTimer);$('notice').textContent=message;$('notice').classList.toggle('error-notice',error);$('notice').hidden=false;noticeTimer=setTimeout(()=>$('notice').hidden=true,error?9000:3500);}
function setError(id,message){$(id).textContent=message;$(id).hidden=!message;}
function plain(record){return Object.fromEntries(fields.map(f=>[f,record[f]??(f==='tags'?[]:'')]).concat(record.flow_id?[['flow_id',record.flow_id]]:[]));}
function accept(result){if(result.state){state=result.state;refreshOpenEditors();render();}return result;}
async function act(action,args={}){try{return accept(await api(action,args));}catch(e){notice(e.message,true);throw e;}}
function bind(id,event,fn){$(id).addEventListener(event,e=>Promise.resolve(fn(e)).catch(()=>{}));}
// Calendar and typing share the same field and the same final commit path.
let timeChoice=null;
function cancelTimePicker(){timeChoice=null;$('time-picker').close();}
function chooseTime(input,date){
  const match=input.value.trim().match(/[ T](\d{1,2})(?::(\d{1,2}))?(?::(\d{1,2}))?$/);
  const fallback=/^\d{4}/.test(input.value.trim())?['0','0','0']:localNow().slice(11).split(':');
  const values=match?[match[1],match[2]||'0',match[3]||'0']:fallback;
  timeChoice={input,date,dataset:state?.dataset,generation:formGeneration};
  for(const [i,id] of ['time-hour','time-minute','time-second'].entries())$(id).value=values[i].padStart(2,'0');
  $('time-date').textContent=date;setError('time-error','');$('time-picker').showModal();
}
function setTimePicker(){
  if(!timeChoice)return;
  const values=['time-hour','time-minute','time-second'].map(id=>$(id).value.trim());
  if(values.some((value,i)=>!/^\d{1,2}$/.test(value)||Number(value)>(i?59:23))){setError('time-error','Use hours 0-23 and minutes and seconds 0-59.');return;}
  const choice=timeChoice;
  cancelTimePicker();
  if(choice.dataset!==state?.dataset||choice.generation!==formGeneration)return;
  choice.input.value=choice.date+' '+values.map(value=>value.padStart(2,'0')).join(':');
  choice.input.dispatchEvent(new Event('input',{bubbles:true}));
  choice.input.dispatchEvent(new Event('change',{bubbles:true}));
}
bind('time-cancel','click',cancelTimePicker);bind('time-set','click',setTimePicker);
$('time-picker').addEventListener('cancel',event=>{event.preventDefault();cancelTimePicker();});
for(const id of ['time-hour','time-minute','time-second']){
  bind(id,'focus',()=>$(id).select());
  bind(id,'keydown',event=>{if(event.key==='Enter'){event.preventDefault();setTimePicker();}});
}
function connectCalendar(id, calendarId=id+'-calendar') {
  const input=$(id), calendar=$(calendarId);
  const seed=()=>{
    const match=input.value.trim().match(/^(\d{4})(?:-(\d{1,2})(?:-(\d{1,2}))?)?(?:[ T]|$)/);
    return match?`${match[1]}-${(match[2]||'1').padStart(2,'0')}-${(match[3]||'1').padStart(2,'0')}`:localNow().slice(0,10);
  };
  if(window.FlowNative){
    // A native picker reports Set even when the same date was chosen, so its
    // time can still be changed. An HTML date change event does not do that.
    calendar.type='button';
    calendar.addEventListener('click',async()=>{
      const dataset=state?.dataset,generation=formGeneration;
      try{const result=await api('pick_date',{date:seed()});if(!result.canceled&&result.date&&dataset===state?.dataset&&generation===formGeneration)chooseTime(input,result.date);}
      catch(error){notice(error.message,true);}
    });
  }else{
    calendar.addEventListener('pointerdown',()=>{calendar.value=seed();});
    calendar.addEventListener('focus',()=>{calendar.value=seed();});
    calendar.addEventListener('change',()=>{if(calendar.value)chooseTime(input,calendar.value);});
  }
}
function bindDateInput(id, commit, report=message=>notice(message,true)) {
  const input=$(id);
  connectCalendar(id);
  bind(id,'change',async()=>{
    const value=input.value,dataset=state?.dataset;
    try{
      const result=value.trim()?await api('normalize_input',{field:'date',value}):{value:''};
      if(input.value!==value||state?.dataset!==dataset)return;
      input.value=result.value;
      await commit();
    }catch(error){report(error.message);}
  });
  bind(id,'keydown',event=>{if(event.key==='Enter'){event.preventDefault();input.blur();}});
}
const displayDate=value=>value.endsWith(' 00:00:00')?value.slice(0,10):value;

// Editable choices live inside the dialog so they also work in Android WebView.
const flowChoices=(()=>{
  let active=null,dataset=null;
  const controls=[];
  function close(){
    if(!active)return false;
    const visible=!active.list.hidden;
    active.list.hidden=true;active.input.setAttribute('aria-expanded','false');
    active.input.removeAttribute('aria-activedescendant');active=null;return visible;
  }
  function highlight(control,index){
    control.index=index;
    [...control.list.children].forEach((row,i)=>row.setAttribute('aria-selected',String(i===index)));
    if(index<0)control.input.removeAttribute('aria-activedescendant');
    else {const row=control.list.children[index];control.input.setAttribute('aria-activedescendant',row.id);row.scrollIntoView({block:'nearest'});}
  }
  function choose(control,value){
    const input=control.input;
    if(input.dataset.field==='tags'){
      const comma=input.value.lastIndexOf(',');
      input.value=comma<0?value:input.value.slice(0,comma+1)+' '+value;
    }else input.value=value;
    input.dispatchEvent(new Event('input',{bubbles:true}));
    close();
    input.dispatchEvent(new Event('change',{bubbles:true}));
  }
  function draw(control){
    const query=control.query.toLocaleLowerCase();
    const values=control.values.filter(value=>value.toLocaleLowerCase().includes(query));
    const signature=JSON.stringify(values);
    // Background sync must not replace a row while the user is touching it.
    if(signature!==control.signature){
      control.signature=signature;control.matches=values;
      control.list.replaceChildren(...values.map((value,index)=>{
        const row=el('button','flow-choice',value);row.type='button';row.tabIndex=-1;
        row.id=control.list.id+'-'+index;row.setAttribute('role','option');row.setAttribute('aria-selected','false');
        row.addEventListener('pointerdown',event=>event.preventDefault());
        row.addEventListener('click',event=>{event.preventDefault();choose(control,value);});
        return row;
      }));
      highlight(control,-1);
    }
    control.list.hidden=!values.length;
    control.input.setAttribute('aria-expanded',String(values.length>0));
  }
  function open(control,query=''){
    if(active!==control){close();active=control;highlight(control,-1);}
    control.query=query;draw(control);
  }
  for(const input of document.querySelectorAll('[data-choices]')){
    const wrapper=el('div','flow-combobox'),list=el('div','flow-choices');
    const label=input.parentElement.firstChild.textContent.trim();
    list.id=input.id+'-choices';list.hidden=true;list.setAttribute('role','listbox');
    list.setAttribute('aria-label',label+' choices');input.setAttribute('aria-label',label);
    input.before(wrapper);wrapper.append(input,list);
    input.setAttribute('role','combobox');input.setAttribute('aria-autocomplete','list');
    input.setAttribute('aria-haspopup','listbox');input.setAttribute('aria-controls',list.id);input.setAttribute('aria-expanded','false');
    const control={input,list,wrapper,values:[],matches:[],query:'',index:-1,signature:null};controls.push(control);
    input.addEventListener('focus',()=>open(control));
    input.addEventListener('click',()=>open(control));
    input.addEventListener('input',()=>{
      highlight(control,-1);
      open(control,(input.dataset.field==='tags'?input.value.split(',').at(-1):input.value).trim());
    });
    input.addEventListener('blur',()=>{if(active===control)close();});
    input.addEventListener('keydown',event=>{
      if(event.isComposing)return;
      if(event.key==='ArrowDown'||event.key==='ArrowUp'){
        event.preventDefault();if(active!==control)open(control);
        if(control.matches.length){const step=event.key==='ArrowDown'?1:-1;highlight(control,control.index<0?(step>0?0:control.matches.length-1):(control.index+step+control.matches.length)%control.matches.length);}
      }else if(event.key==='Escape'&&active===control){if(close()){event.preventDefault();event.stopImmediatePropagation();}}
      else if(event.key==='Enter'&&active===control&&control.index>=0){event.preventDefault();event.stopImmediatePropagation();choose(control,control.matches[control.index]);}
    },true);
  }
  document.addEventListener('pointerdown',event=>{if(active&&!active.wrapper.contains(event.target))close();});
  return {close,refresh(){
    if(dataset!==state.dataset){close();dataset=state.dataset;}
    for(const control of controls){
      const values=state.vocabulary[control.input.dataset.choices]||[];
      control.values=control.input.dataset.field==='category'?[...new Set(['Uncategorized',...values])]:values;
    }
    if(active)draw(active);
  }};
})();

function hint(data){const missing=required.filter(([k])=>!String(data[k]??'').trim()).map(([,n])=>n);return missing.length===0?'':(missing.length===1?missing[0]:missing.length===2?missing.join(' and '):missing.slice(0,-1).join(', ')+', and '+missing.at(-1))+' required';}

function render(){
  $('dataset').textContent=fileLabel(state.dataset_name||state.dataset||'No file open');
  $('dataset').title=fileLabel(state.file_location||'On this phone');
  $('storage-warning').hidden=!state.storage_warning;
  $('storage-message').textContent=state.storage_warning||'';
  $('retry-save').hidden=!state.file_pending;
  $('undo').disabled=!state.undo;$('undo').title=state.undo||'Undo';$('redo').disabled=!state.redo;$('redo').title=state.redo||'Redo';
  $('add-open').disabled=!state.dataset;
  document.querySelectorAll('[data-page]').forEach(n=>n.disabled=!state.dataset&&n.dataset.page!=='files');
  if(!state.dataset)navigate('files');
  for(const [key,,vocab] of filterDefs)for(const selected of filters[key])if(!state.vocabulary[vocab].includes(selected))filters[key].delete(selected);
  flowChoices.refresh();
  renderFlows();renderAccounts();renderFiles();
  if(page==='graphs')loadGraph();
  experimental.changed();
}
function matchingFlows(){const q=$('search').value.trim().toLocaleLowerCase();return state.flows.filter(f=>{
  if(q&&!fields.map(k=>Array.isArray(f[k])?f[k].join(' '):f[k]).join(' ').toLocaleLowerCase().includes(q))return false;
  return filterDefs.every(([k])=>!filters[k].size||(k==='tags'?f.tags.some(t=>filters[k].has(t)):filters[k].has(f[k])));
});}
function renderFlows(){
  $('filters').replaceChildren(...filterDefs.map(([k,label,vocab])=>{const n=el('button','chip'+(filters[k].size?' selected':''),`${label}: ${filters[k].size||'All'}`);n.title=[...filters[k]].join(', ')||'All';n.onclick=()=>openPicker(label,state.vocabulary[vocab],filters[k],()=>renderFlows(),true);return n;}));
  const flows=matchingFlows();$('count').textContent=`${flows.length} of ${state.flows.length}`;
  const nodes=[];let day='';
  for(const f of flows){
    if(f.date.slice(0,10)!==day){day=f.date.slice(0,10);nodes.push(el('div','day-heading',formatDate(day)));}
    const row=el('button','flow-row');row.dataset.id=f.flow_id;row.setAttribute('aria-label',`${f.name}, ${f.amount} ${f.units}, ${f.from_account} to ${f.to_account}`);
    const top=el('div','flow-top'),qty=el('span','flow-quantity',f.amount_display);qty.append(el('span','flow-unit',f.units));top.append(el('span','flow-name',f.name),qty);
    const route=el('div','flow-route');route.append(document.createTextNode(f.from_account),uiIcon('M4 12h16m-6-6 6 6-6 6','arrow'),document.createTextNode(f.to_account));
    const meta=el('div','flow-meta');meta.append(el('span','status '+f.status,f.status),el('span','',f.category));
    if(f.date.length>10)meta.append(el('span','',f.date.slice(11)));
    if(f.tags.length)meta.append(el('span','',f.tags.map(t=>'#'+t).join(' ')));
    if(f.notes)meta.append(uiIcon('M5 6h14M5 12h14M5 18h14','notes-icon','Has notes'));
    row.append(top,route,meta);row.onclick=()=>openEditor(f);nodes.push(row);
  }
  if(!flows.length){const n=el('div','empty');n.append(el('strong','',state.flows.length?'No matching flows':'No flows yet'),document.createTextNode(state.flows.length?'Change the search or reset the filters.':'Add a transfer, or open a file from Files.'));nodes.push(n);}
  $('flow-list').replaceChildren(...nodes);
}
function formatDate(d){const parts=d.split('-').map(Number),date=new Date(parts[0],parts[1]-1,parts[2]);return Number.isNaN(+date)?d:date.toLocaleDateString('en-US',{month:'short',day:'numeric',year:'numeric'});}
function renderAccounts(){
  if(document.activeElement!==$('as-of'))$('as-of').value=displayDate(state.as_of);
  $('basis').value=state.basis;
  $('account-list').replaceChildren(...state.accounts.map(a=>{
    const row=el('button','account-row');const b=el('span','balance',a.balance_display);b.append(el('small','',a.units));
    row.append(el('strong','',a.name),el('small','',`Confirmed ${a.confirmed_display}`),b);row.onclick=()=>openAnchor(a);return row;
  }));
  if(!state.accounts.length)$('account-list').append(el('div','empty','Accounts appear when a flow references them.'));
}
function renderFiles(){
  renderPeerFile();
  const choosing=!state.dataset;
  document.body.classList.toggle('file-picker',choosing);
  $('files-heading').textContent=choosing?'Open flow':'Files';
  $('file-picker-hint').hidden=!choosing;
  $('file-name').textContent=fileLabel(state.dataset_name||state.dataset||'No file open');
  $('file-location').textContent=state.dataset?fileLabel(state.file_location||'On this phone - flow files'):'Open, create, or join a file.';
  const files=(state.files||state.local_files||state.datasets.map(name=>({key:name,name,location:'On this phone'}))).map(file=>{
    const shared=(state.device?.files||[]).find(f=>f.key===file.key);
    return {...file,name:shared?.name||file.name,shared:!!shared};
  });
  files.sort((a,b)=>fileLabel(a.name).localeCompare(fileLabel(b.name))||Number(a.shared)-Number(b.shared)||a.location.localeCompare(b.location)||a.key.localeCompare(b.key));
  $('dataset-list').replaceChildren(...files.map(file=>{
    const active=file.key===state.dataset,row=el('div','dataset-row'),b=el('button','dataset-item'+(active?' active':'')),label=el('span','file-label');
    const shared=file.shared,title=el('span','file-name-line');
    title.append(el('span','',fileLabel(file.name)),el('small','file-kind'+(shared?' shared':''),shared?'Shared':'Local'));
    const duplicate=files.some(other=>other.key!==file.key&&other.shared===shared&&fileLabel(other.name)===fileLabel(file.name));
    const location=file.key.startsWith('document:')||duplicate?fileLabel(file.location):'On this phone';
    label.append(title,el('small','muted',location));b.append(label,el('span','',active?'Open':'>'));
    b.disabled=fileBusy;b.onclick=()=>switchDataset(file.key.startsWith('document:')?'open_document':'open_dataset',file.key.startsWith('document:')?{key:file.key}:{name:file.key}).catch(()=>{});row.append(b);
    if(!file.key.startsWith('document:')&&!(state.device?.files||[]).some(f=>f.key===file.key)){
      const remove=el('button','text-button danger delete-dataset','Delete');
      remove.setAttribute('aria-label','Delete '+fileLabel(file.name));remove.disabled=fileBusy;
      remove.onclick=()=>{deletingFile=file;setError('delete-file-error','');$('delete-file-message').textContent=`Delete ${fileLabel(file.name)} from this phone? Other devices keep only edits they already received. This cannot be undone.`;$('delete-file-confirm').showModal();};
      row.append(remove);
    }
    return row;
  }));
  if(!files.length)$('dataset-list').append(el('p','small muted','No saved files on this phone.'));
  fileControls();
}
async function switchDataset(action,args={}){return fileAction(action,args);}
function resetView(){editorBase=null;anchorBase=null;queuedFlowFields.clear();queuedAnchorFields.clear();experimental.reset();formGeneration++;draft=null;draftDefaults=null;editing=null;submitted='';$('search').value='';Object.values(filters).forEach(s=>s.clear());resetGraphs();}
function navigate(next){if(state&&!state.dataset)next='files';if(next!=='graphs'&&graphExpanded)setGraphExpanded(false);if(next!=='files')nearbyStop();page=next;document.querySelectorAll('.page').forEach(n=>n.classList.toggle('active',n.id===page));document.querySelectorAll('[data-page]').forEach(n=>n.classList.toggle('active',n.dataset.page===page));window.scrollTo(0,0);if(page==='graphs')loadGraph();if(page==='accounts')act('view').catch(()=>{});experimental.setActive(page==='experimental');}
document.querySelectorAll('[data-page]').forEach(n=>n.onclick=()=>navigate(n.dataset.page));

function formData(){const d=Object.fromEntries(fields.map(f=>[f,$('f-'+f).value]));d.tags=d.tags.split(',').map(s=>s.trim()).filter(Boolean);if(editing)d.flow_id=editing;return d;}
function updateHint(){const data=formData();$('clear-flow').disabled=adding||(!editing&&!draftChanged(data));const missing=hint(data);$('required-hint').textContent=editing?'Edits save automatically.':missing||'Ready to add';$('flow-buttons').hidden=!!editing;$('add-flow').disabled=adding||!!editing||!!missing;$('existing-actions').hidden=!editing;}
function fillForm(data){flowChoices.close();for(const f of fields)$('f-'+f).value=f==='tags'?data.tags.join(', '):data[f]??'';$('f-calendar').value=data.date.slice(0,10);updateHint();}
function openEditor(record=null){if(!state?.dataset)return;formGeneration++;formTail=Promise.resolve(true);editing=record?.flow_id||null;editorBase=record?plain(record):null;flowRevision=record?.edit_revision||null;queuedFlowFields.clear();const data=record?plain(record):(draft||newDraft());fillForm(data);submitted=editing?JSON.stringify(data):'';$('editor-title').textContent=editing?'Edit Flow':'Add Flow';setError('form-error','');$('editor').showModal();$('editor').querySelector('.sheet-body').scrollTop=0;}
function stash(){if(!editing){const data=formData();draft=draftChanged(data)?data:null;}updateHint();}
function commitField(field=null){
  if(!editing){stash();
    if(!['date','amount'].includes(field)||!$('f-'+field).value.trim())return Promise.resolve(true);
    const value=$('f-'+field).value,generation=formGeneration;
    return api('normalize_input',{field,value}).then(result=>{
      if(!editing&&generation===formGeneration&&$('f-'+field).value===value){$('f-'+field).value=result.value;stash();setError('form-error','');}return true;
    }).catch(e=>{if(generation===formGeneration)setError('form-error',e.message);return false;});
  }
  const data=formData(),recordId=editing,generation=formGeneration;
  const changed=(field?[field]:fields).filter(f=>JSON.stringify(data[f])!==JSON.stringify(queuedFlowFields.has(f)?queuedFlowFields.get(f):editorBase?.[f]));
  if(!changed.length)return formTail;
  const missing=hint(data);if(missing){setError('form-error',missing);return Promise.resolve(false);}
  const values=Object.fromEntries(changed.map(f=>[f,data[f]]));
  changed.forEach(f=>queuedFlowFields.set(f,data[f]));
  formTail=formTail.then(async()=>{
    if(generation!==formGeneration)return false;
    const baseline=Object.fromEntries(changed.map(f=>[f,editorBase[f]]));
    try{
      const result=await api('update_flow',{flow:{flow_id:recordId,...values},baseline,revision:flowRevision});
      if(generation===formGeneration){
        const shown=result.state.flows.find(r=>r.flow_id===recordId);
        if(shown)flowRevision=advanceRevision(flowRevision,shown.edit_revision,changed.filter(f=>JSON.stringify(result.record[f])===JSON.stringify(shown[f])));
        for(const f of changed){
          editorBase[f]=result.record[f];
          if(JSON.stringify(queuedFlowFields.get(f))===JSON.stringify(values[f]))queuedFlowFields.delete(f);
          if(JSON.stringify(formData()[f])===JSON.stringify(values[f]))$('f-'+f).value=f==='tags'?result.record[f].join(', '):result.record[f];
        }
        setError('form-error','');
      }
      accept(result);return true;
    }catch(e){
      if(generation===formGeneration){
        for(const f of changed)if(JSON.stringify(queuedFlowFields.get(f))===JSON.stringify(values[f]))queuedFlowFields.delete(f);
        setError('form-error',e.message);
      }
      return false;
    }
  });
  return formTail;
}
for(const f of fields){
  $('f-'+f).addEventListener('input',stash);
  $('f-'+f).addEventListener('change',()=>commitField(f));
  $('f-'+f).addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.isComposing&&f!=='notes'){e.preventDefault();commitField(f);$('f-'+fields[Math.min(fields.indexOf(f)+1,fields.length-1)]).focus();}});
}
async function closeEditor(){flowChoices.close();const saved=await commitField();const error=$('form-error').textContent;$('editor').close();if(!saved)notice(error||'Changes were not saved. Reopen the flow to edit.',true);}
bind('editor-close','click',closeEditor);
$('editor').addEventListener('cancel',event=>{event.preventDefault();closeEditor();});
connectCalendar('f-date','f-calendar');
bind('clear-flow','click',async()=>{await formTail;formGeneration++;editing=null;editorBase=null;queuedFlowFields.clear();draft=null;submitted='';fillForm(newDraft());$('editor-title').textContent='Add Flow';setError('form-error','');});
bind('add-open','click',()=>openEditor());
bind('add-flow','click',async()=>{if(adding)return;const data=formData();adding=true;updateHint();try{accept(await api('add_flow',{flow:data}));formGeneration++;draft=null;fillForm(newDraft());$('editor').close();notice('Flow added.');}catch(e){setError('form-error',e.message);}finally{adding=false;updateHint();}});
bind('copy-flow','click',async()=>{if(!await commitField())return;const r=await act('copy_flow',{flow_id:editing});editing=r.record.flow_id;editorBase=plain(r.record);flowRevision=r.state.flows.find(f=>f.flow_id===editing)?.edit_revision||null;queuedFlowFields.clear();submitted=JSON.stringify(plain(r.record));fillForm(r.record);$('required-hint').textContent='Duplicate created.';});
bind('delete-flow','click',async()=>{await formTail;await act('delete_flow',{flow_id:editing,revision:flowRevision});editing=null;submitted='';$('editor').close();notice('Flow deleted. Undo is available.');});

function openPicker(title,values,selection,onChange,allowAll=false){pickerConfig={title,values,selection,onChange,allowAll};$('picker-title').textContent=title;$('picker-search').value='';renderPicker();$('picker').showModal();}
function renderPicker(){const c=pickerConfig,q=$('picker-search').value.toLocaleLowerCase();const nodes=[];
  if(c.allowAll&&!q){const all=el('label','picker-choice');const input=el('input');input.type='checkbox';input.checked=!c.selection.size;input.onchange=()=>{c.selection.clear();c.onChange();renderPicker();};all.append(input,document.createTextNode('All'));nodes.push(all);}
  c.values.filter(v=>v.toLocaleLowerCase().includes(q)).forEach(v=>{const row=el('label','picker-choice'),input=el('input');input.type='checkbox';input.checked=c.selection.has(v);input.onchange=()=>{input.checked?c.selection.add(v):c.selection.delete(v);c.onChange();if(c.allowAll)renderPicker();};row.append(input,document.createTextNode(v));nodes.push(row);});
  if(!nodes.length)nodes.push(el('p','muted','No matching choices.'));$('picker-options').replaceChildren(...nodes);
}
bind('picker-search','input',renderPicker);bind('picker-done','click',()=>$('picker').close());
bind('search','input',renderFlows);bind('reset','click',()=>{$('search').value='';Object.values(filters).forEach(s=>s.clear());renderFlows();});
for(const action of ['undo','redo'])bind(action,'click',async()=>{await formTail;await act(action);});
bindDateInput('as-of',()=>act('view',{as_of:$('as-of').value}));bind('basis','change',()=>act('view',{basis:$('basis').value}));
let anchorClosed=null;
function openAnchor(a,onClose=null){anchorClosed=onClose;anchorTail=Promise.resolve(true);$('anchor-cancel').hidden=!onClose;anchorRecord=a;anchorRevision=a.edit_revision||null;anchorBase={opening_at:a.opening_at,opening_amount:a.opening_amount??''};queuedAnchorFields.clear();$('anchor-title').textContent=`${a.name} / ${a.units}`;$('anchor-date').value=displayDate(a.opening_at);$('anchor-amount').value=a.opening_amount??'';setError('anchor-error','');$('anchor').showModal();}
let anchorTail=Promise.resolve(true);
function saveAnchor(){
  const a=anchorRecord;if(!a)return Promise.resolve(true);
  const input={opening_at:$('anchor-date').value,opening_amount:$('anchor-amount').value};
  const changed=Object.keys(input).filter(f=>input[f]!==String(queuedAnchorFields.has(f)?queuedAnchorFields.get(f):anchorBase[f])&&!(f==='opening_at'&&!queuedAnchorFields.has(f)&&input[f]===displayDate(anchorBase[f])));
  if(!changed.length)return anchorTail;
  const values=Object.fromEntries(changed.map(f=>[f,input[f]]));
  changed.forEach(f=>queuedAnchorFields.set(f,input[f]));
  anchorTail=anchorTail.then(async()=>{
    const baseline=Object.fromEntries(changed.map(f=>[f,anchorBase[f]]));
    try{
      const result=await api('save_anchor',{name:a.name,units:a.units,...values,baseline,revision:anchorRevision});
      const current=result.state.accounts.find(c=>c.name===a.name&&c.units===a.units);
      if(anchorRecord===a&&current){anchorRevision=advanceRevision(anchorRevision,current.edit_revision,changed);for(const f of changed){anchorBase[f]=current[f]??'';if(queuedAnchorFields.get(f)===values[f])queuedAnchorFields.delete(f);const input=$(f==='opening_at'?'anchor-date':'anchor-amount');if(input.value===values[f])input.value=f==='opening_at'?displayDate(anchorBase[f]):anchorBase[f];}setError('anchor-error','');}
      accept(result);return true;
    }catch(e){if(anchorRecord===a){for(const f of changed)if(queuedAnchorFields.get(f)===values[f])queuedAnchorFields.delete(f);setError('anchor-error',e.message);}return false;}
  });return anchorTail;
}
function refreshOpenEditors(){
  if(editing&&editorBase&&$('editor').open){
    const record=state.flows.find(f=>f.flow_id===editing);
    if(!record){setError('form-error','This flow was deleted on another device.');return;}
    const current=formData(), shown=[];
    const pending=f=>queuedFlowFields.has(f)||document.activeElement===$('f-'+f)||JSON.stringify(current[f])!==JSON.stringify(editorBase[f]);
    for(const f of fields){
      if(pending(f))continue;
      $('f-'+f).value=f==='tags'?record[f].join(', '):record[f];editorBase[f]=record[f];shown.push(f);
    }
    flowRevision=advanceRevision(flowRevision,record.edit_revision,shown,shown.length===fields.length);
    updateHint();
  }
  if(anchorRecord&&anchorBase&&$('anchor').open){
    const account=state.accounts.find(a=>a.name===anchorRecord.name&&a.units===anchorRecord.units);
    if(!account){setError('anchor-error','This account is no longer referenced.');return;}
    const shown=[];
    for(const [field,id] of [['opening_at','anchor-date'],['opening_amount','anchor-amount']]){
      if(queuedAnchorFields.has(field)||document.activeElement===$(id))continue;
      if($(id).value===String(anchorBase[field])||field==='opening_at'&&$(id).value===displayDate(anchorBase[field])){
        anchorBase[field]=account[field]??'';$(id).value=field==='opening_at'?displayDate(account[field]):anchorBase[field];shown.push(field);
      }
    }
    anchorRevision=advanceRevision(anchorRevision,account.edit_revision,shown,shown.length===2);
  }
}
function finishAnchor(saved){const callback=anchorClosed;anchorClosed=null;$('anchor').close();callback?.(saved);}
async function closeAnchor(){if(!await saveAnchor())return;if(anchorClosed){const current=state.accounts.find(a=>a.name===anchorRecord.name&&a.units===anchorRecord.units);if(current?.opening_amount==null){setError('anchor-error','Starting balance required.');return;}}finishAnchor(true);}
async function cancelAnchor(){if(!anchorClosed)return closeAnchor();await anchorTail;finishAnchor(false);}
bind('anchor-cancel','click',cancelAnchor);
bindDateInput('anchor-date',saveAnchor,message=>setError('anchor-error',message));bind('anchor-amount','change',saveAnchor);bind('anchor-done','click',closeAnchor);
$('anchor').addEventListener('cancel',event=>{event.preventDefault();cancelAnchor();});
bind('anchor-amount','focus',()=>{const n=$('anchor-amount');n.setSelectionRange(n.value.length,n.value.length);});
bind('new-file-toggle','click',()=>{const box=$('new-file-fields');box.hidden=!box.hidden;$('new-file-toggle').setAttribute('aria-expanded',String(!box.hidden));if(!box.hidden)$('new-dataset-name').focus();});
bind('new-dataset','click',async()=>{try{await switchDataset('new_dataset',{name:$('new-dataset-name').value});$('new-dataset-name').value='';$('new-file-fields').hidden=true;$('new-file-toggle').setAttribute('aria-expanded','false');}catch(_){}});
bind('camp','click',async()=>{await switchDataset('camp');navigate('flows');});
function fileControls(){peerControls();for(const id of ['open-file','new-file-toggle','new-dataset','camp','delete-file-yes','delete-file-no'])$(id).disabled=fileBusy;$('save-as').disabled=fileBusy||!state?.dataset;document.querySelectorAll('.dataset-item,.delete-dataset').forEach(n=>n.disabled=fileBusy);}
async function fileAction(action,args={}){
  if(fileBusy)return {canceled:true};fileBusy=true;fileControls();
  try{await formTail;await anchorTail;await experimental.flushPreferences();const choosing=!state?.dataset,r=await api(action,args);if(r.state){if(action!=='delete_dataset'||r.state.dataset!==state?.dataset)resetView();accept(r);if(choosing&&state.dataset)navigate('flows');notice(action==='delete_dataset'?'File deleted from this phone.':`Opened ${fileLabel(state.dataset_name||state.dataset)}`);}return r;}
  catch(e){notice(e.message,true);throw e;}finally{fileBusy=false;fileControls();}
}
bind('delete-file-no','click',()=>{$('delete-file-confirm').close();deletingFile=null;});
bind('delete-file-yes','click',async()=>{if(!deletingFile)return;try{await fileAction('delete_dataset',{name:deletingFile.key});$('delete-file-confirm').close();deletingFile=null;}catch(error){setError('delete-file-error',error.message);}});
bind('open-file','click',()=>fileAction('pick_open'));
bind('save-as','click',()=>fileAction('save_as'));
bind('retry-save','click',async()=>{await act('retry_save');notice('Saved to the selected file.');});

// Graph views belong to this device and file, keyed by account/unit pairs.
const graphPairKey=pairs=>JSON.stringify([...new Set(pairs.map(p=>JSON.stringify(p)))].sort());
let graphSettingsKey=null,graphSettingsLoad=null,graphSettingsSaved='',graphAnchorGeneration=0;
function resetGraphs(){
  graphGeneration++;graphDateGeneration++;graphAnchorGeneration++;graphPairs=[];graphInitialized=false;graphData=null;graphDataKey=null;
  graphSettingsKey=null;graphSettingsLoad=null;graphSettingsSaved='';
  graphView={start:null,end:null,fit:false};graphDateDirty.clear();graphInteracting=false;graphReload=false;
  $('graph-start').value='';$('graph-end').value='Present';$('graph-combined').checked=false;$('graph-basis').value='Including Planned';
  setError('graph-error','');setGraphExpanded(false);graphChart?.destroy();graphChart=null;
}
function setGraphExpanded(unit){
  graphExpanded=!!unit;document.body.classList.toggle('graph-expanded',graphExpanded);
  graphChart?.setExpanded(unit||null);graphChart?.resize();
}
function graphLabels(){
  const nodes=graphPairs.map(([account,unit])=>{
    const label=el('span','graph-pair'),dot=el('i','graph-swatch');
    dot.style.background=window.FlowGraphs.colorForPair(account,unit,graphPairs);
    label.append(dot,document.createTextNode(`${account} (${unit})`));return label;
  });
  $('graph-selected').replaceChildren(...(nodes.length?nodes:[document.createTextNode('Select accounts and units')]));
}
function saveGraphSelection(){
  const current=state.dataset,pairs=graphPairs.map(p=>[...p]);
  state.graph_selection=pairs;
  graphSelectionTail=graphSelectionTail.catch(()=>{}).then(()=>api('graph_selection',{current,pairs})).catch(error=>{
    if(state?.dataset===current)setError('graph-error',error.message);
  });
}
async function restoreGraphSettings(current,key){
  const identity=JSON.stringify([current,key]);
  if(graphSettingsKey!==identity){
    graphSettingsKey=identity;graphSettingsSaved='';
    graphView={start:null,end:null,fit:false};
    $('graph-basis').value='Including Planned';$('graph-combined').checked=false;
    const generation=graphDateGeneration;
    graphSettingsLoad=api('view_preferences',{current,section:'graphs',key}).then(result=>{
      if(graphSettingsKey!==identity||state?.dataset!==current||generation!==graphDateGeneration)return;
      const value=result.value;
      if(!value)return;
      graphView={start:typeof value.start==='string'?value.start:null,end:typeof value.end==='string'?value.end:null,fit:false};
      if(['Confirmed','Including Pending','Including Planned'].includes(value.basis))$('graph-basis').value=value.basis;
      $('graph-combined').checked=value.combined===true;
    });
  }
  await graphSettingsLoad;
}
function saveGraphSettings(){
  if(!state?.dataset||!graphPairs.length||!graphView.start)return;
  const current=state.dataset,key=graphPairKey(graphPairs),value={start:graphView.start,end:graphView.end,basis:$('graph-basis').value,combined:$('graph-combined').checked};
  const signature=JSON.stringify([current,key,value]);
  if(signature===graphSettingsSaved)return;
  graphSettingsSaved=signature;
  api('view_preferences',{current,section:'graphs',key,value}).catch(error=>{
    if(graphSettingsSaved===signature)graphSettingsSaved='';
    if(state?.dataset===current)setError('graph-error',error.message);
  });
}
async function requestGraphAnchors(){
  const current=state.dataset,selection=graphPairKey(graphPairs),generation=++graphAnchorGeneration;
  for(const [name,units] of graphPairs){
    if(state?.dataset!==current||selection!==graphPairKey(graphPairs)||generation!==graphAnchorGeneration)return;
    const account=state.accounts.find(a=>a.name===name&&a.units===units);
    if(account?.opening_amount===null||account?.opening_amount===undefined){
      if(!account)return;
      const saved=await new Promise(resolve=>openAnchor(account,resolve));
      if(!saved)return;
    }
  }
  if(state?.dataset===current&&selection===graphPairKey(graphPairs))loadGraph();
}
bind('graph-select','click',()=>{
  const choices=new Map(state.accounts.map(a=>[`${a.name} (${a.units})`,[a.name,a.units]]));
  const selected=new Set(graphPairs.map(p=>`${p[0]} (${p[1]})`));
  openPicker('Accounts and units',[...choices.keys()],selected,()=>{
    graphInitialized=true;graphPairs=[...selected].map(k=>choices.get(k));
    graphDateGeneration++;graphDateDirty.clear();
    saveGraphSelection();loadGraph();requestGraphAnchors();
  });
});
bind('graph-basis','change',()=>{saveGraphSettings();return loadGraph();});
bind('graph-combined','change',()=>{saveGraphSettings();return loadGraph();});
for(const id of ['graph-start','graph-end']){
  connectCalendar(id);
  bind(id,'input',()=>{graphDateDirty.add(id);graphDateVersions.set(id,(graphDateVersions.get(id)||0)+1);});
  bind(id,'keydown',event=>{if(event.key==='Enter'){event.preventDefault();$(id).blur();}});
  bind(id,'change',async()=>{
    const raw=$(id).value,current=state?.dataset,selection=graphPairKey(graphPairs),generation=graphDateGeneration;
    const version=(graphDateVersions.get(id)||0)+1;graphDateVersions.set(id,version);
    const isCurrent=()=>generation===graphDateGeneration&&version===graphDateVersions.get(id)&&current===state?.dataset&&selection===graphPairKey(graphPairs);
    try{
      const present=id==='graph-end'&&(!raw.trim()||raw.trim().toLowerCase()==='present');
      if(id==='graph-start'&&!raw.trim())throw new Error('Enter a starting date and time.');
      const normalized=present?null:(await api('normalize_input',{field:'date',value:raw})).value;
      if(!isCurrent())return;
      graphView[id==='graph-start'?'start':'end']=normalized;graphView.fit=false;
      graphDateDirty.delete(id);$(id).value=normalized||'Present';
      await loadGraph();
    }catch(error){if(isCurrent())setError('graph-error',error.message);}
  });
}
bind('graph-reset','click',()=>{
  graphDateGeneration++;graphDateDirty.clear();graphView={start:null,end:null,fit:true};return loadGraph();
});
async function loadGraph(){
  if(!state?.dataset)return;if(graphInteracting){graphReload=true;return;}const gen=++graphGeneration,current=state.dataset;
  if(!graphInitialized){graphPairs=Array.isArray(state.graph_selection)?state.graph_selection.map(p=>[...p]):[];graphInitialized=true;}
  const retained=graphPairs.filter(p=>state.accounts.some(a=>a.name===p[0]&&a.units===p[1]));
  if(retained.length!==graphPairs.length){graphPairs=retained;saveGraphSelection();}
  graphLabels();$('graph-reset').disabled=!graphPairs.length;
  if(!graphPairs.length){graphData=null;graphDataKey=null;graphSettingsKey=null;setGraphExpanded(false);graphChart?.destroy();graphChart=null;$('charts').replaceChildren(el('div','empty','Select accounts and units to graph their balances.'));setError('graph-error','');return;}
  try{
    await restoreGraphSettings(current,graphPairKey(graphPairs));
    if(gen!==graphGeneration||state?.dataset!==current)return;
    const args={pairs:graphPairs.map(p=>[...p]),basis:$('graph-basis').value,combined:$('graph-combined').checked};
    const choiceKey=JSON.stringify([graphPairKey(graphPairs),args.basis,args.combined]);
    if(graphView.fit)args.fit=true;
    else{if(graphView.start)args.start=graphView.start;if(graphView.end)args.end=graphView.end;}
    try{
      const data=await api('graph',args);if(gen!==graphGeneration||state?.dataset!==current)return;
      graphData=data;graphDataKey=choiceKey;
      graphView={start:data.start,end:graphView.fit||graphView.end?data.end:null,fit:false};
      if(!graphDateDirty.has('graph-start')&&document.activeElement!==$('graph-start'))$('graph-start').value=data.start;
      if(!graphDateDirty.has('graph-end')&&document.activeElement!==$('graph-end'))$('graph-end').value=graphView.end?data.end:'Present';
      setError('graph-error','');drawGraphs();saveGraphSettings();
    }catch(error){if(gen===graphGeneration&&state?.dataset===current){
      if(graphDataKey!==choiceKey){graphData=null;graphDataKey=null;setGraphExpanded(false);graphChart?.destroy();graphChart=null;$('charts').replaceChildren();}
      setError('graph-error',error.message);
    }}
  }catch(error){if(gen===graphGeneration&&state?.dataset===current)setError('graph-error',error.message);}
}
function drawGraphs(){
  if(!graphData)return;
  if(!graphChart){
    graphChart=new window.FlowGraphs({container:$('charts'),onExpand:setGraphExpanded,onInteraction:active=>{
      graphInteracting=active;
      if(active)graphGeneration++;
      else Promise.resolve().then(()=>{if(graphReload&&!graphInteracting){graphReload=false;loadGraph();}});
    },onViewport:range=>{
      graphReload=false;
      graphDateGeneration++;graphDateDirty.clear();graphView={start:range.start,end:range.end,fit:false};
      $('graph-start').value=range.start;$('graph-end').value=range.end;saveGraphSettings();loadGraph();
    }});
  }
  graphChart.setData(graphData);
}

let peerCatalog=null, peerBusy=false, peerDeviceList='', peerDeviceEpoch=0;
const deviceFile=()=>state?.device?.files?.find(f=>f.key===state.dataset);
function peerControls(){
  const shared=deviceFile();
  $('peer-share').hidden=!!shared;
  $('peer-share').disabled=fileBusy||peerBusy||!state?.dataset;
  $('peer-unshare').hidden=!shared;
  for(const id of ['peer-unshare','peer-catalog'])$(id).disabled=fileBusy||peerBusy;
  document.querySelectorAll('.peer-join,.peer-forget').forEach(n=>n.disabled=fileBusy||peerBusy);
}
function renderPeerDevice(){
  const s=state?.device||{}, count=s.peers?.length||0, errors=s.peer_errors||{};
  $('peer-status').textContent=s.error||s.discovery_error||(!s.enabled?'Pairing is optional. Other devices cannot see unshared files.':
    (s.running?'Sharing is active while flow is open.':'Sharing is paused.')+' '+count+' paired device'+(count===1?'':'s')+'.');
  $('peer-devices-label').hidden=!count;
  const devices=JSON.stringify((s.peers||[]).map(p=>[p.peer_id,p.name,p.address,errors[p.peer_id]||'']));
  if(devices!==peerDeviceList){
    peerDeviceList=devices;
    $('peer-devices').replaceChildren(...(s.peers||[]).map(p=>{
      const row=el('div','peer-device'),b=el('button','text-button peer-forget','Forget');
      row.append(el('strong','',p.name),el('small','muted',' '+p.address+' '),b);
      if(errors[p.peer_id])row.append(el('small','peer-device-error muted',errors[p.peer_id]));
      b.onclick=()=>withPeer(async()=>{
        peerDeviceEpoch++;
        try{
          const r=await api('peer_forget',{peer_id:p.peer_id});
          applyDevice(r);peerCatalog=null;renderPeerCatalog();notice('Device forgotten.');
        }finally{peerDeviceEpoch++;}
      });
      return row;
    }));
  }
  peerControls();
}
function renderPeerFile(){
  const doc=state.dataset?.startsWith('document:'), shared=deviceFile(), replica=state.peer_file||{};
  $('peer-copy').hidden=!doc;
  $('peer-file-state').textContent=!state.dataset?'Open a local file to share it.':shared?'Shared with your paired devices: '+fileLabel(shared.name):
    doc&&replica.dataset?'Document copy of a shared file. Reopen the registered phone file to exchange changes.':replica.dataset?'Sharing is stopped on this phone. Local edits are saved.':'Only on this device until you share it.';
  renderPeerDevice();
}
function renderPeerCatalog(){
  const box=$('peer-catalog-list');box.replaceChildren();
  if(peerCatalog===null)return;
  if(!peerCatalog.length){box.append(el('p','small muted','No shared files found. Make sure a paired device has flow open and has shared a file.'));return;}
  for(const f of peerCatalog){
    const local=(state.device?.files||[]).find(v=>v.dataset===f.dataset),row=el('div','peer-file');
    row.append(el('strong','',fileLabel(f.name)),el('small','muted',(f.peer_name||'Paired device')+' | '+f.dataset.replaceAll('-','').slice(0,10)));
    if(local){row.append(el('p','small muted','Already shared on this phone.'));}
    else{
      const join=el('button','outline peer-join','Join file');row.append(join);
      join.onclick=()=>withPeer(async()=>{await fileAction('peer_join',{name:f.name,dataset:f.dataset,peer_id:f.peer_id});renderPeerCatalog();});
    }
    box.append(row);
  }
}
function applyDevice(result){if(result.device&&state){state.device=result.device;renderPeerFile();}}
async function withPeer(callback){
  if(fileBusy||peerBusy)return;peerBusy=true;peerControls();
  try{await callback();}catch(error){notice(error.message,true);}
  finally{peerBusy=false;peerControls();}
}
bind('peer-share','click',()=>withPeer(async()=>{
  const r=await fileAction('peer_share',{current:state.dataset});
  if(r.state)notice('File shared. Paired devices can now find it under Shared files.');
}));
bind('peer-unshare','click',()=>withPeer(async()=>{accept(await api('peer_unshare',{current:state.dataset}));peerCatalog=null;renderPeerCatalog();notice('Sharing stopped. Your phone copy is kept.');}));
bind('peer-catalog','click',()=>withPeer(async()=>{const r=await api('peer_catalog');applyDevice(r);peerCatalog=r.catalog;renderPeerCatalog();}));

// Only an explicit tap opens discovery. Polling must never create another
// window or approve a request, and a late result cannot reopen a closed panel.
let nearbyActive=false,nearbyBusy=false,nearbyTimer=null,nearbyEpoch=0,nearbyView={},nearbyList='',nearbyMessage='',nearbyPolls=0;
function nearbyPaint(){
  const v=nearbyView,req=nearbyActive&&v.request,items=nearbyActive&&!req?(v.devices||[]):[];
  $('nearby-start').hidden=nearbyActive||!$('pair-panel').open;
  $('nearby-stop').hidden=!nearbyActive;
  $('nearby-verify').hidden=!req;
  $('nearby-fallback').hidden=!nearbyActive||!!req;
  $('nearby-message').textContent=nearbyMessage||(req?'':nearbyActive?(items.length?'Choose a device.':(nearbyPolls>=3?'Still looking. Keep Pair device open on both devices. Already paired devices are listed below. If they do not appear, check Device not listed? below.':'Looking for nearby devices...')):'');
  $('nearby-lookup').disabled=nearbyBusy;
  $('nearby-approve').disabled=nearbyBusy||!!req?.approved;
  $('nearby-approve').hidden=!req||req.direction==='outgoing'||!!req.approved;
  $('nearby-cancel').disabled=nearbyBusy;
  if(req){
    $('nearby-name').textContent=req.name;
    $('nearby-hint').textContent=req.approved?'Waiting for '+req.name+' to confirm.':'Pair with this device?';
  }else{
    $('nearby-name').textContent='';
  }
  const sig=JSON.stringify(items.map(p=>[p.peer_id,p.name,p.address]));
  if(sig!==nearbyList){
    nearbyList=sig;
    $('nearby-candidates').replaceChildren(...items.map(p=>{
      const duplicate=items.some(other=>other.peer_id!==p.peer_id&&other.name===p.name);
      const b=el('button','outline',p.name+(duplicate?' ('+p.address+')':''));
      b.onclick=()=>nearbyAction('request',{peer_id:p.peer_id});
      return b;
    }));
  }
  for(const b of $('nearby-candidates').querySelectorAll('button'))b.disabled=nearbyBusy;
  const addr=state?.device?.addresses?.join(' / ')||state?.device?.address||'';
  $('nearby-local-address').textContent=addr?'This device: '+addr:'';
}
function nearbyStop(msg=''){
  if(!nearbyActive)return;
  nearbyEpoch++;nearbyActive=false;nearbyBusy=false;clearTimeout(nearbyTimer);
  nearbyView={};nearbyMessage=msg;nearbyPaint();
  // The native onStop lifecycle also closes the pairing window.
  api('peer_pair',{mode:'close'}).catch(()=>{});
}
async function nearbyAction(mode,args={}){
  if(mode==='open'){
    if(nearbyActive)return;
    nearbyEpoch++;nearbyActive=true;nearbyView={};nearbyMessage='';nearbyPolls=0;
  }else if(!nearbyActive||nearbyBusy){return;}
  const epoch=nearbyEpoch,manual=mode!=='poll';
  if(manual){nearbyBusy=true;nearbyMessage='';}
  clearTimeout(nearbyTimer);
  nearbyPaint();
  try{
    const r=await api('peer_pair',{mode,...args});
    if(epoch!==nearbyEpoch)return;
    if(r.device){state.device=r.device;renderPeerDevice();}
    const wasComparing=!!nearbyView.request;
    nearbyView=r.nearby;
    if(mode==='poll')nearbyPolls++;
    if(nearbyView.paired?.length){nearbyStop('Paired. Open Shared files to join a file.');return;}
    if(!nearbyView.open){nearbyStop(nearbyView.message||'Pairing ended. Choose Pair device to try again.');return;}
    if(manual||nearbyView.request||nearbyView.devices?.length)nearbyMessage='';
    if(mode==='poll'&&wasComparing&&!nearbyView.request)nearbyMessage='Pairing ended. Choose a device to try again.';
    if(nearbyView.message)nearbyMessage=nearbyView.message;
  }catch(error){
    if(epoch!==nearbyEpoch)return;
    if(mode==='open'){nearbyStop(error.message);return;}
    nearbyMessage=error.message||'Could not reach the other device.';
  }finally{
    if(epoch===nearbyEpoch){
      if(manual)nearbyBusy=false;
      nearbyPaint();clearTimeout(nearbyTimer);
      if(nearbyActive&&!nearbyBusy)nearbyTimer=setTimeout(()=>nearbyAction('poll'),1800);
    }
  }
}
bind('nearby-start','click',()=>nearbyAction('open'));
bind('nearby-stop','click',()=>nearbyStop());
bind('nearby-approve','click',()=>{const r=nearbyView.request;if(r&&!r.approved)nearbyAction('approve',{request_id:r.id});});
bind('nearby-cancel','click',()=>{const r=nearbyView.request;if(r)nearbyAction('cancel',{request_id:r.id});});
bind('nearby-lookup','click',()=>{const address=$('nearby-address').value.trim();if(address)nearbyAction('lookup',{address});});
bind('pair-panel','toggle',()=>{if($('pair-panel').open)nearbyAction('open');else nearbyStop();});

function scheduleSync(delay=2000){clearTimeout(syncTimer);if(!syncPaused&&!document.hidden)syncTimer=setTimeout(pollSync,delay);}
async function pollSync(force=false){
  if(syncBusy){syncAgain=true;return;}
  if(fileBusy||(!force&&(syncPaused||document.hidden))){scheduleSync();return;}
  if(!state?.device?.enabled){scheduleSync();return;}
  syncBusy=true;
  try{
    if(state.device?.enabled){const r=await api('peer_poll');if(r.state)accept(r);else if(r.device){state.device=r.device;renderPeerDevice();}}
  }
  catch(error){if(state?.device){state.device.error=error.message;renderPeerDevice();}}
  finally{syncBusy=false;if(syncAgain){syncAgain=false;setTimeout(()=>pollSync(force||syncPaused),0);}else scheduleSync();}
}
window.flowResume=()=>{syncPaused=false;if(page==='accounts')act('view').catch(()=>{});scheduleSync(0);};
document.addEventListener('visibilitychange',()=>{if(document.hidden){nearbyStop();clearTimeout(syncTimer);}else{syncPaused=false;scheduleSync(0);}});

window.flowBack=()=>{if(experimental.expanded){experimental.setExpanded(false);return true;}if(graphExpanded){setGraphExpanded(false);return true;}if(flowChoices.close())return true;for(const id of ['time-picker','delete-file-confirm','map-detail','picker','anchor','editor'])if($(id).open){if(id==='time-picker')cancelTimePicker();else if(id==='editor')closeEditor();else if(id==='anchor')cancelAnchor();else $(id).close();return true;}if(page!==(state?.dataset?'flows':'files')){navigate('flows');return true;}return false;};
window.flowPause=()=>{nearbyStop();syncPaused=true;clearTimeout(syncTimer);experimental.pause();const saves=[];if($('editor').open)saves.push(commitField());if($('anchor').open)saves.push(saveAnchor());Promise.all(saves).then(()=>pollSync(true)).catch(()=>{});};
window.addEventListener('resize',()=>{if(page==='graphs')graphChart?.resize();});
const experimental=new window.FlowExperimental({api,getState:()=>state,getFlows:matchingFlows,accept,notice,dateControl:bindDateInput,pickUnits:openPicker});
async function init(){try{accept(await api('init'));accept(await api('view'));if(state.dataset)navigate('flows');scheduleSync(0);}catch(e){$('dataset').textContent='Could not open';notice(e.message,true);}}
init();
