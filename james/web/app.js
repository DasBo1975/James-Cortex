'use strict';
const $ = id => document.getElementById(id);
const form = document.querySelector('form');
const statusText = msg => { $('status').textContent = msg; };
const phase = {requested:'Angefordert', executed:'Ausgeführt', confirmed:'Rückgabe erhalten',
  failed:'Fehlgeschlagen', denied:'Nicht freigegeben', uncertain:'Nicht eindeutig prüfbar',
  cancelled:'Abgebrochen', none:'Antwort ohne Werkzeugaufruf', ambiguous:'Ziel unklar',
  missing:'Keine passende Information', searching:'Suche läuft', reading:'Lese Daten',catalogued:'Suche in den Treffern dieses Dialogzugs'};
const labels = {running:'Läuft', done:'Fertig', cancelled:'Abgebrochen', limited:'Limit erreicht',
  guarded:'Ausgabe begrenzt · siehe Diagnose',
  interrupted:'Unterbrochen', error:'Fehler bei der Modellantwort'};
let info, chat = null, active = null, history = [], loading = false;
let general={name:'James',zone:'UTC'},ui={},brokerLabels={};
sessionStorage.removeItem('testSession');
let leaveLibrary;
function element(type, text, cls) {
  const el = document.createElement(type);
  el.textContent = text;
  if (cls) el.className = cls;
  return el;
}
// Shared by the connection, model and speech directories.
function settingsCard(title,description,state='pending',label=''){
  const card=element('details','','connectionCard'),head=element('summary','');
  const name=element('span','','connText'),badge=element('span','');
  name.append(element('strong',title),element('small',description));
  head.append(name,badge);card.append(head);
  card.indicate=(value,message)=>{
    badge.className='signal '+value;
    badge.textContent=message||stateNames[value]||ui.unchecked;
  };
  card.indicate(state,label);
  return card;
}
function inlineHelp(parent,text){
  const button=element('button','i','inlineHelp'),note=element('p',text,'inlineNote');
  button.type='button';button.title=text;button.setAttribute('aria-label',text);
  button.setAttribute('aria-expanded','false');note.hidden=true;
  button.onclick=()=>{note.hidden=!note.hidden;button.setAttribute('aria-expanded',String(!note.hidden))};
  parent.append(button);parent.after(note);
}
async function request(path, data) {
  const headers={};
  const response = await fetch('/api/' + path, data ? {
    method:'POST', headers:{...headers,'Content-Type':'application/json'}, body:JSON.stringify(data)
  } : {headers});
  if (response.status === 401) {
    location.replace('/');
    throw new Error('Bitte neu anmelden.');
  }
  if(!response.ok&&path==='memory')throw Error(response.status===403?ui.memDenied:response.status===409?ui.memConflict:ui.memUnavailable);
  if (!response.ok) throw new Error((await response.json().catch(() => ({}))).error || 'Dienst nicht erreichbar.');
  return response;
}
function toggle(open) {
  $('rail').classList.toggle('open', open);
  $('menu').setAttribute('aria-expanded', String(open));
  $('settingsMenu').setAttribute('aria-expanded',String(open));
  $('memMenu').setAttribute('aria-expanded', String(open));
}
function lock(busy) {
  loading = busy;
  if(info)updateActions();
  for (const id of ['model','limit','new','send','edit']) $(id).disabled = busy;
  $('limit').disabled=busy||!$('model').value;
  $('logout').disabled = !!active;
  $('list').inert = busy;
  $('currentChat').disabled = busy;
  $('send').hidden = !!active;
  $('stop').hidden = !active && history.at(-1)?.state !== 'running';
  $('stop').disabled = !!active;
}
let selecting=false,searchSeq=0,searchTimer,deleting=false;
const marked=new Set();
function updateActions(){
  $('markChats').textContent=selecting?ui.endMark:ui.markChats;
  $('dropAll').hidden=$('dropChats').hidden=!selecting;
  $('dropChats').textContent=ui.dropChats+' ('+marked.size+')';
  $('dropChats').disabled=!marked.size||deleting||loading;
  $('dropAll').disabled=!info.chats.length||deleting||loading;
}
async function removeChats(all){
  if(loading||deleting)return;
  const rows=info.chats.filter(r=>all||marked.has(r.id));
  if(!rows.length)return;
  const what=all?ui.ownAll:rows.slice(0,5).map(r=>r.title).join('\n')+(rows.length>5?'\n…':'');
  if(!confirm(ui.confirmDrop+'\n\n'+what+'\n('+rows.length+')'))return;
  deleting=true;updateActions();$('list').inert=true;
  try{
    const snapshot=Object.fromEntries(rows.map(r=>[r.id,r.version]));
    const result=await (await request('conversations',{action:'remove',confirmed:true,snapshot})).json();
    if(result.removed!==rows.length)throw Error();
    info.chats=info.chats.filter(r=>!Object.hasOwn(snapshot,r.id));
    marked.clear();selecting=false;
    if(Object.hasOwn(snapshot,chat)){
      chat=null;history=[];$('turns').replaceChildren();$('empty').hidden=false;
      modelPicker(info.defaultModel);
    }
    list();
  }catch{ $('chatNote').textContent=ui.chatIssue; }
  finally{deleting=false;$('list').inert=loading;updateActions()}
}
$('markChats').onclick=()=>{if(!deleting){selecting=!selecting;marked.clear();list()}};
$('dropChats').onclick=()=>removeChats(false);
$('dropAll').onclick=()=>removeChats(true);
async function list() {
  const seq=++searchSeq;
  updateActions();
  $('chatNote').textContent='';
  $('filter').setAttribute('aria-label',ui.chatLookup);
  $('list').replaceChildren();
  const current=info.chats.find(row=>row.id===chat);
  $('chatCount').textContent=info.chats.length;
  $('currentChat').hidden=!current;
  $('currentTitle').textContent=current?.title || '';
  $('currentChat').title=current?.title || '';
  const query=$('filter').value.trim();
  let ids;
  if(query){
    try{
      const data=await (await request('conversations',{action:'search',query})).json();
      if(seq!==searchSeq)return;
      ids=new Set(data.ids);
      if(!ids.size)$('chatNote').textContent=ui.chatEmpty;
    }catch{if(seq===searchSeq)$('chatNote').textContent=ui.chatIssue;return}
  }
  for(const row of info.chats){
    if(ids&&!ids.has(row.id))continue;
    const btn = element('button', row.title);
    btn.title = row.title;
    btn.setAttribute('aria-current', String(row.id === chat));
    if(selecting){
      const label=element('label','','chatChoice'),check=element('input','');
      check.type='checkbox';check.checked=marked.has(row.id);
      check.onchange=()=>{if(check.checked)marked.add(row.id);else marked.delete(row.id);updateActions()};
      label.append(check,element('span',row.title));$('list').append(label);
    }else{
      btn.onclick = () => openChat(row.id);
      $('list').append(btn);
    }
  }
}
function modelPicker(wanted){
  const picker=$('model');
  if(info.member)wanted=info.defaultModel;
  picker.replaceChildren(new Option(ui.mNone,''),...info.models.map(m=>new Option(m.label,m.id)));
  picker.value=info.models.some(m=>m.id===wanted)?wanted:'';
  picker.parentElement.hidden=$('limit').parentElement.hidden=!!info.member||!info.models.length;
  $('localLabel').hidden=!!info.models.length;
  modelInfo();
}

function modelPanel(){
  const root=$('modelPanel'),status=$('modelResult'),editor=$('modelEditor');
  let cfg,editing=null,busy=false,ticket='',choices=[];
  const btn=(key,fn,cls='')=>{
    const b=element('button',ui[key],cls);b.type='button';b.onclick=fn;return b;
  };
  const msg=(text,bad=false)=>{status.textContent=text;status.className=bad?'error':''};
  function formField(parent,key,value,type='text'){
    const label=element('label',ui[key]),input=document.createElement('input');
    input.type=type;input.value=value;input.autocomplete='off';
    label.append(input);parent.append(label);return input;
  }
  function modelExpert(old,allowed,access,id){
      const expert=element('details',''),fields=element('div','','general');
      const ctx=formField(fields,'mContext',old?.context||8192,'number'),limit=formField(fields,'mOutput',old?.max_output||512,'number');
      ctx.min=17;limit.min=16;
      const initial=formField(fields,'mStartLimit',old?.initial??Math.min(512,+limit.value),'number');
      const wait=formField(fields,'mWait',old?.timeout??180,'number');
      initial.min=16;wait.min=1;
      function hint(field,key){
        const label=field.parentElement,wrap=element('div',''),help=element('details','','paramHelp');
        const summary=element('summary','ⓘ '+ui[key]);
        summary.setAttribute('aria-label',ui[key]+' · '+ui.mExplain);
        label.replaceWith(wrap);label.firstChild.remove();
        field.setAttribute('aria-label',ui[key]);
        help.append(summary,element('p',ui[key+'Help']));wrap.append(help,label);
      }
      for(const [field,k] of [[ctx,'mContext'],[limit,'mOutput'],[initial,'mStartLimit'],[wait,'mWait']])hint(field,k);
      const opts=element('div','','general'),settings=new Map();
      const toggle=element('input','');toggle.type='checkbox';
      toggle.checked=Object.keys(old?.options||{}).length>0;
      const enable=element('label','','modelToggle');enable.append(toggle,element('span',ui.mExtended));
      toggle.onchange=()=>{opts.hidden=!toggle.checked};toggle.onchange();
      for(const k of allowed||[]){
        const key='opt_'+k;
        let f;
        if(k==='cache_prompt'||k==='usage'||k==='read_tools'){
          const l=element('label',ui[key]);f=element('select','');
          f.append(new Option(k==='read_tools'?ui.mDisabled:ui.mServerDefault,''),new Option(ui.mEnabled,'true'));
          if(k==='cache_prompt')f.append(new Option(ui.mDisabled,'false'));
          l.append(f);opts.append(l);
        }else{
          f=formField(opts,key,'','number');f.step=k==='top_k'?'1':'any';f.placeholder=ui.mServerDefault;
        }
        f.value=old?.options?.[k]??'';hint(f,key);settings.set(k,f);
        const info=element('small','','scope');
        f.parentElement.after(info);
        const describe=()=>{info.textContent=f.value===''?(k==='read_tools'?ui.mDisabled:ui.mInherited):ui.mRequested};
        f.oninput=describe;describe();
      }
      const reset=btn('mResetProfile',()=>{
        ctx.value=8192;limit.value=512;initial.value=512;wait.value=180;
        for(const f of settings.values()){f.value='';f.oninput()}
        toggle.checked=false;toggle.onchange();
      });
      const readOptions=()=>{
        const result={};
        if(toggle.checked)for(const [k,f] of settings){
          if(f.value!=='')result[k]=f.tagName==='SELECT'?f.value==='true':Number(f.value);
        }
        return result;
      };
      expert.append(element('summary',ui.mExpert),element('p',ui.mExpertHint),fields);
      const sample=access?.defaults?.[id];
      if(access?.unavailable?.length){
        const report=element('section','','modelReport');
        report.append(element('strong',ui.mUnsupported));
        report.append(element('p',ui.mBlockedExplanation,'scope'));
        if(sample)report.append(element('small',ui.mObserved+' · '+access.observed));
        for(const k of access.unavailable){
          const field=element('details','','paramHelp');
          const val=sample?.[k];
          const display=typeof val==='number'?ui.mInherited+' · '+val.toLocaleString(general.language,{maximumFractionDigits:6}):ui.mUnavailable;
          field.append(element('summary','ⓘ '+ui['opt_'+k]+' · '+display),element('p',ui['opt_'+k+'Help']));
          report.append(field);
        }
        expert.append(report);
      }
      if(settings.size)expert.append(enable,element('p',ui.mExtendedHelp,'scope'),opts);
      expert.append(reset);
      return {expert,read:()=>({context:ctx.value,max_output:limit.value,initial:initial.value,timeout:wait.value,options:readOptions()})};
  }
  async function send(action,fields={}){
    if(busy)return;
    busy=true;root.inert=true;msg(ui.mChecking);
    try{
      const data=await (await request('models',{action,revision:cfg?.revision,...fields})).json();
      if(data.problem){if(action==="probe"&&data.problem==="mAuth"){$("modelAuth").checked=true;invalidate()}msg(ui[data.problem]||ui.mInvalid,true);status.scrollIntoView({block:'nearest'});return}
      msg('');
      return data;
    }catch{msg(ui.mOffline,true)}
    finally{root.inert=false;busy=false}
  }
  async function refresh(data){
    if(!data)return;
    cfg=data;editing=null;editor.hidden=true;$('modelKey').value='';
    if(!run){
      $('modelHits').replaceChildren();$('modelProgress').hidden=true;$('modelSearchStatus').textContent='';
      $('modelNetwork').replaceChildren(...cfg.networks.map(n=>new Option(n,n)),new Option(ui.mCustom,''));
      $('modelNetwork').onchange();
      $('portDefaults').textContent=(cfg.typical||[]).join(' · ');
    }
    const cards=$('modelCards'),def=$('defaultModel');
    cards.replaceChildren();def.replaceChildren(new Option(ui.mNone,''));
    if(!cfg.servers.length)cards.append(element('p',ui.mEmptyServers,'scope'));
    for(const s of cfg.servers){
      const card=settingsCard(s.name,s.models.map(m=>m.label).join(' · ')||ui.mNone),head=element('div','','connectionActions');
      const diagnostic=element('div','','scope');
      diagnostic.setAttribute('role','status');
      head.append(btn('check',async()=>{
        card.indicate('pending',ui.mChecking);
        diagnostic.textContent=ui.mChecking;
        const r=await send('check',{id:s.id});
        card.indicate(r?'ready':'error',r?ui.vReady:'');
        diagnostic.textContent=r?[ui[r.provider],ui.mCatalog+' · '+r.count].filter(Boolean).join(' · '):status.textContent;
        if(r){
          showModels(diagnostic,r.choices);
          r.states.forEach((state,i)=>{if(state==='absent')diagnostic.append(element('p',s.models[i].label+' · '+ui.m_absent))});
        }
      }),btn('mEdit',()=>edit(s)),btn('mRemove',async()=>{
        if(confirm(ui.mConfirmRemove+' '+s.name))await apply('remove',{id:s.id});
      }));
      head.lastElementChild.dataset.action='remove';
      card.append(element('p',s.address+' · '+(s.auth?ui.mProtected:ui.mAnonymous),'scope'),diagnostic,head);
      if(!s.models.length)card.append(element('p',ui.mNone));
      for(const m of s.models){
        def.add(new Option(s.name+' · '+m.label,m.id));
        const row=element('div','','modelBar'),out=element('span','','scope');
        out.setAttribute('role','status');
        row.append(element('strong',m.label+(cfg.default===m.id?' · '+ui.mStandard:'')),
          btn('mTest',async()=>{
            if(!confirm(ui.mConfirmTest+' '+m.label))return;
            out.textContent=ui.mChecking;
            const r=await send('test',{id:s.id,model:m.id,confirm:true});
            out.textContent=r?ui.mSuccess+' · '+r.ms+' ms':status.textContent;
          }));
        const {expert,read}=modelExpert(m,s.options,s.access,m.upstream);
        expert.append(btn('mSaveProfile',()=>apply('tune',{id:s.id,model:m.id,profile:read()})));
        card.append(row,element('small',m.upstream+' · '+m.context+' / '+m.max_output),out,expert);
      }
      cards.append(card);
    }
    def.value=cfg.default;
    $('modelDefaultBox').hidden=def.options.length===1;
  }
  async function apply(action,d){
    const data=await send(action,d);
    if(!data)return;
    const prev=$('model').value;
    await refresh(data);
    info=await (await request('info')).json();
    modelPicker(chat||$('question').value?prev:info.defaultModel);
    msg(ui.mSaved);status.scrollIntoView({block:'nearest'});
  }
  function invalidate(){
    ticket='';choices=[];$('modelChoices').replaceChildren();$('saveModels').hidden=true;
    const mode=$('modelApi').value;
    $('manualWrap').hidden=mode!=='manual';
    $('modelGuide').textContent=ui['mGuide_'+mode]||ui.mGuide_auto;
    $('modelLogin').hidden=!$('modelAuth').checked;
    if(!$('modelAuth').checked)$('modelKey').value='';
    msg('');
  }
  function edit(s,address=''){
    editing=s;editor.hidden=false;
    $('modelName').value=s?.name||'';
    $('modelURL').value=s?.address||address;
    $('modelApi').value=s?.api||'auto';
    $('manualID').value=s?.manual||'';
    $('modelAuth').checked=!!s?.auth;
    $('modelKey').value='';$('modelKey').placeholder=s?.auth?ui.mRetain:'';
    invalidate();$('modelName').focus();
  }
  $('manualID').oninput=invalidate;
  $('modelApi').onchange=invalidate;
  $('modelAuth').onchange=invalidate;
  $('modelKey').oninput=invalidate;
  $('modelURL').oninput=()=>{$('modelKey').value='';invalidate()};
  $('addModelServer').onclick=()=>edit(null);
  $('cancelModels').onclick=()=>{invalidate();$('modelKey').value='';editor.hidden=true};
  $('saveDefault').onclick=()=>apply('default',{model:$('defaultModel').value});
  let run=null;
  const results=$('modelHits'),progress=$('modelProgress'),report=$('modelSearchStatus');
  $('modelNetwork').onchange=()=>{$('customScope').hidden=false;$('modelRange').value=$('modelNetwork').value};
  $('modelRange').oninput=()=>{$('modelNetwork').value=''};
  function searching(active){
    $('findModels').hidden=active;
    $('cancelSearch').hidden=!active;
    $('searchOptions').inert=active;
    $('cancelSearch').disabled=false;
  }
  async function searchCall(data){
    const r=await (await request('models',data)).json();
    if(r.problem)throw Error(ui[r.problem]||ui.mInvalid);
    return r;
  }
  const categories=['confirmed','protected','other'];
  let rendered=0;
  function showModels(parent,models){
    const rows=Object.entries(models||{});
    if(!rows.length)return;
    const list=element('ul','','foundModels');
    for(const [name,state] of rows){
      const line=element('li','');
      line.append(element('span',name),element('small',ui['m_'+state]||ui.m_listed));
      list.append(line);
    }
    if(rows.length<=3)parent.append(list);
    else{
      const details=element('details','');
      details.append(element('summary',ui.models+' · '+rows.length+' · '+rows[0][0]+' …'),list);
      parent.append(details);
    }
  }
  function displaySearch(r){
    progress.hidden=false;progress.max=r.total||1;progress.value=r.done;
    const percent=r.total?Math.floor(100*r.done/r.total):100;
    const count=r.hits.filter(h=>h.group==='confirmed').length;
    report.textContent=ui['mSearch_'+r.state]+' · '+percent+' % · '+r.done+' / '+r.total+' · '+ui.mConfirmedCount+' '+count;
    if(!results.children.length){
      rendered=0;
      for(const group of categories){
        const section=element(group==='other'?'details':'section','','foundGroup '+group);
        section.hidden=true;
        section.append(element(group==='other'?'summary':'h4',''));
        results.append(section);
      }
    }
    for(const h of r.hits.slice(rendered)){
      const group=categories.includes(h.group)?h.group:'other';
      const section=results.children[categories.indexOf(group)];
      const card=element('div','','modelCard'),row=element('div','','modelBar');
      row.append(element('strong',h.address));
      if(group!=='other'){
        const use=btn('mUse',()=>{
          const existing=cfg.servers.find(s=>s.address===h.address);
          edit(existing,h.address);
          if(!existing){
            $('modelName').value=h.address.split('://')[1];
            $('modelApi').value=({mOllamaType:'ollama',mLMStudio:'lmstudio',mKobold:'kobold'})[h.provider]||'auto';
            $('modelAuth').checked=group==='protected';
            invalidate();
          }
          if(group==='protected')msg(ui.mVerifyFirst);
          editor.scrollIntoView({block:'nearest'});
        });
        row.append(use);
      }
      card.append(row,element('small',[ui[h.provider],ui[h.state],h.path].filter(Boolean).join(' · ')));
      if(group==='confirmed')showModels(card,h.models);
      section.append(card);section.hidden=false;
      section.firstElementChild.textContent=ui['mGroup_'+group]+' · '+(section.children.length-1);
    }
    rendered=r.hits.length;
    if(!r.total)report.textContent=ui.mOwnIgnored;
    else if(!r.hits.length&&r.state==='complete')results.append(element('p',ui.mNotFound));
  }
  $('cancelSearch').onclick=()=>{
    if(!run)return;
    run.stop=true;$('cancelSearch').disabled=true;
    report.textContent=ui.mStopping;
  };
  $('findModels').onclick=async()=>{
    if(run)return;
    const current={stop:false};
    run=current;searching(true);results.replaceChildren();progress.hidden=true;
    report.textContent=ui.mChecking;
    try{
      let r=await searchCall({action:'discover',network:$('modelRange').value.trim(),
        scheme:$('modelScheme').value,typical:$('modelTypical').checked,ports:$('modelPort').value});
      displaySearch(r);
      while(r.state==='running'){
        if(!current.stop)await new Promise(resolve=>setTimeout(resolve,400));
        r=await searchCall({action:current.stop?'cancel':'progress',search:r.search});
        displaySearch(r);
      }
    }catch(e){report.textContent=e.message||ui.mOffline}
    finally{run=null;searching(false)}
  };
  $('probeModels').onclick=async()=>{
    invalidate();
    const address=$('modelURL').value.trim(),auth=$('modelAuth').checked;
    const acceptHttp=/^http:\/\//i.test(address);
    if(acceptHttp&&!confirm(ui.mHttp))return;
    const api=$('modelApi').value,manual=$('manualID').value.trim();
    if(api==='manual'&&!manual)return msg(ui.mManualRequired,true);
    if(api==='manual'&&!confirm(ui.mConfirmManual))return;
    const r=await send('probe',{id:editing?.id,address,api,manual,confirm:api==='manual',auth,acceptHttp,key:auth?$('modelKey').value:''});
    if(!r)return;
    $('modelKey').value='';ticket=r.ticket;
    if(!$('modelName').value.trim())$('modelName').value=address.split('://').pop().split('/')[0];
    const box=$('modelChoices');
    box.append(element('strong',ui[r.provider]||ui.mCompatible),element('p',api==='manual'?ui.mVerified:ui.mListed,'scope'));
    if(editing?.models.some(m=>!Object.hasOwn(r.choices,m.upstream)))box.append(element('p',ui.mMissing,'error'));
    for(const [id,state] of Object.entries(r.choices)){
      const old=editing?.models.find(m=>m.upstream===id);
      const card=element('div','','modelCard'),line=element('label','','modelToggle'),pick=document.createElement('input');
      pick.type='checkbox';pick.checked=!!old;line.append(pick,element('strong',id),element('small',ui['m_'+state]));
      const controls=element('div',''),name=element('div','','general');
      const label=formField(name,'mLabel',old?.label||id.split('/').pop());
      const {expert,read}=modelExpert(old,r.options,r.access,id);
      pick.onchange=()=>{controls.hidden=!pick.checked};pick.onchange();
      controls.append(name,expert);card.append(line,controls);box.append(card);
      choices.push(()=>pick.checked?{upstream:id,label:label.value,...read()}:null);
    }
    $('saveModels').hidden=false;
    msg(ui.mCatalog+' · '+choices.length);
    box.scrollIntoView({block:'nearest'});
  };
  $('saveModels').onclick=()=>{
    const models=choices.map(read=>read()).filter(Boolean);
    if(editing?.models.some(m=>!models.some(n=>n.upstream===m.upstream))&&!confirm(ui.mConfirmMissing))return;
    apply('save',{id:editing?.id,ticket,name:$('modelName').value,models});
  };
  async function load(){await refresh(await send('view'))}
  $('admin').addEventListener('languagechange',()=>{if(cfg)refresh(cfg)});
  $('modelAdminHint').hidden=true;
  root.hidden=false;
  load();
}
function modelInfo() {
  const m = info.models.find(m => m.id === $('model').value);
  document.querySelector('#empty p').textContent=m?ui.mWelcome:ui.intro;
  $('limit').disabled=!m;
  if(!m) return statusText(ui.noModel);
  $('limit').max = m.max_output;
  $('limit').value = Math.min(m.initial || 512, m.max_output);
  statusText(ui.mContext+' · '+m.context.toLocaleString(general.language));
}
// Model output is data. Never insert HTML, attributes or URLs supplied by a model.
function formatAnswer(root,text) {
  function inline(parent,line) {
    for(const part of line.split(/(\*\*[^*]+\*\*|__[^_]+__|`[^`]+`)/g).entries()){
      const [i,s]=part;
      if(!(i%2))parent.append(s);
      else if(s.startsWith('`'))parent.append(element('code',s.slice(1,-1)));
      else parent.append(element('strong',s.slice(2,-2)));
    }
  }
  const lines=text.replace(/\r\n?/g,'\n').split('\n');
  const cells=s=>s.trim().replace(/^\||\|$/g,'').split('|').map(v=>v.trim());
  const out=document.createDocumentFragment();
  let block;
  for(let i=0;i<lines.length;i++){
    const line=lines[i],heading=line.match(/^(#{1,6})\s+(.+)/),item=line.match(/^\s*([-*+]|\d+\.)\s+(.+)/);
    if(!line.trim()){block=null;continue}
    if(/^ {0,3}(?:-{3,}|_{3,}|\*{3,})\s*$/.test(line)){
      out.append(document.createElement('hr'));block=null;
    }else if(line.startsWith('```')){
      const code=[];
      while(++i<lines.length&&!lines[i].startsWith('```'))code.push(lines[i]);
      out.append(element('pre',code.join('\n')));block=null;
    }else if(line.includes('|')&&lines[i+1]?.includes('|')&&cells(lines[i+1]).every(x=>/^:?-{3,}:?$/.test(x))&&cells(line).length===cells(lines[i+1]).length){
      const wrap=element('div','','tableScroll'),table=element('table','');
      function row(str,parent,tag){
        const tr=parent.insertRow();
        for(const v of cells(str)){const cell=element(tag,'');inline(cell,v);tr.append(cell)}
      }
      row(line,table.createTHead(),'th');i++;
      const body=table.createTBody();
      while(lines[i+1]?.includes('|'))row(lines[++i],body,'td');
      wrap.tabIndex=0;wrap.append(table);out.append(wrap);block=null;
    }else if(heading){
      const h=element('h'+heading[1].length,'');inline(h,heading[2]);out.append(h);block=null;
    }else{
      const type=item?(item[1].endsWith('.')?'ol':'ul'):'p';
      if(block?.localName!==type){block=element(type,'');out.append(block)}
      if(item){const li=element('li','');inline(li,item[2]);block.append(li)}
      else{if(block.childNodes.length)block.append(element('br',''));inline(block,line)}
    }
  }
  root.replaceChildren(out);
  root.classList.add('formatted');
}

// Display only text already approved by Core. Reading the network never waits
// for the display. Completion, interruption and direct answers flush immediately.
function streamView(answer){
  const feed=$('feed'),node=document.createTextNode('');
  answer.append(node);
  const reduced=matchMedia('(prefers-reduced-motion: reduce)');
  let frame=0,pending='',previous=null,lastFrame=null,credit=0,rate=34;
  function draw(now,final=false){
    frame=0;
    const elapsed=lastFrame===null?0:Math.max(0,now-lastFrame);
    lastFrame=now;
    // Maintain a reserve for the next sentence. Catch up on larger bursts.
    const reserve=Math.max(14,pending.length/1.6);
    credit+=elapsed*Math.max(Math.min(rate,reserve),pending.length/2)/1000;
    let end=final||reduced.matches?pending.length:Math.min(pending.length,Math.floor(credit));
    if(end||final){
      const follow=feed.scrollHeight-feed.scrollTop-feed.clientHeight<90;
      if(end<pending.length&&/[\uD800-\uDBFF]/.test(pending[end-1]))end++;
      node.appendData(pending.slice(0,end));
      pending=pending.slice(end);
      credit=Math.max(0,credit-end);
      if(final)formatAnswer(answer,node.data);
      if(follow)bottom();
    }
    if(pending&&!final)frame=requestAnimationFrame(draw);
  }
  return {
    add(chunk){
      const now=performance.now();
      if(previous!==null&&now-previous>100){
        const incoming=1000*chunk.length/(now-previous);
        rate=.7*rate+.3*Math.min(100,Math.max(20,incoming));
      }
      previous=now;
      if(!pending){
        lastFrame=now;
        credit=node.length?1:Math.min(5,chunk.length);
      }
      pending+=chunk;
      if(!frame)frame=requestAnimationFrame(draw);
    },
    finish(){cancelAnimationFrame(frame);draw(performance.now(),true)}
  };
}

function append(t) {
  $('empty').hidden = true;
  const item = element('article', '');
  const answer = element('div', t.answer, 'answer');
  if(t.answer)formatAnswer(answer,t.answer);
  const identity = element('div', '');
  identity.append(element('small',general.name.toUpperCase()), element('span', t.state ? '' : 'In Bearbeitung', 'scope'));
  item.append(element('div', t.question, 'question'), identity, answer);
  $('turns').append(item);
  return answer;
}
function diagnose(t, answer) {
  const s = t.stats, details = element('details', '');
  const receipts = (s.actions || []).filter(e => !['requested','executed','searching','reading','catalogued'].includes(e.state));
  answer.previousElementSibling.querySelector('.scope').textContent = receipts.length ?
    receipts.map(e => e.source+' '+(e.target||'')+(['switch','dim'].includes(e.kind)?' · Soll '+e.requested+(e.kind==='dim'?' %':'')+' · vorher '+(e.before?.value??'–')+' · danach '+(e.after?.value??'–')+' · ack '+(e.after?.ack??'–')+' ':'')+' · '+(e.reason==='unknown_ref'?'Ungültige Referenz, kein Werteabruf':
      e.reason==='repeat'?'Wiederholung gestoppt':e.kind==='invalid'?'Aufruf abgelehnt':
      e.kind==='find' && e.state==='confirmed'?'Metadaten gefunden':phase[e.state])).join(' | ') :
    (s.actions?.length ? 'Ohne abschließenden Nachweis' : phase[s.action] || (t.state==='running' ? 'Läuft' : 'Text ohne Werkzeugnachweis'));
  if (s.learning) {
    const outcome={verified:'Änderung rückgelesen',found:'Eintrag gefunden',already:'Schon vorhanden',unconfirmed:'Keine Bestätigung',
      disabled:'Lernregel aktiv',no_identity:'Privater Textchat erforderlich',unchanged:'Keine Änderung'};
    answer.previousElementSibling.querySelector('.scope').textContent='Gedächtnis · '+(outcome[s.learning.status]||'Geprüft');
  }
  if (t.state==='guarded') {
    answer.previousElementSibling.querySelector('.scope').textContent += ' · Core-Prüfung · '+(s.guard_reason||'Ausgabe zurückgehalten');
    const why = {repeat:'Wiederholte Anfrage gestoppt.',pending:'Eine Ankündigung blieb ohne Folgeauftrag.',
      'Kein aktueller Zustandsbeleg':'Die vorliegenden Meldungen belegen keinen aktuellen Zustand.',
      'Unbelegter Zustand':'Für die Zustandsaussage fehlt ein passender Nachweis.',
      'Unbestätigtes Aktionsangebot oder Rückfrage':'Nur Lesezugriff. Keine externe Änderung ausgeführt.',
      limit:'Die verfügbaren Abfragerunden sind ausgeschöpft.',exchange_limit:'Die Rückgaben waren zu umfangreich.',
      ref_format:'Ungültige Lesereferenz.',ref_path:'Ungültige Lesereferenz.',empty:'Keine Antwort erhalten.'};
    const reason = why[s.guard_reason] || why[s.closure] || 'Die Antwort ließ sich nicht ausreichend belegen.';
    const evidence = receipts.some(e=>e.kind==='find') && !receipts.some(e=>e.kind==='values')
      ? ' Für die Suche wurden keine Zustandswerte abgerufen.' : '';
    answer.after(element('p','James Cortex · '+reason+evidence+' Verarbeitung beendet.','scope'));
  }
  const route = s.learning?'Gedächtnis':{local:'Lokaler Hinweis',A:'A · Direktauskunft',B:'B · Vorbereitete Antwort',C:'C · Freie Verarbeitung'}[s.route];
  const counted=r=>Number.isSafeInteger(r.prompt_n)&&Number.isSafeInteger(r.cache_n)?r.prompt_n+r.cache_n:null;
  const inputCount=r=>r.prompt_tokens??(counted(r)==null?'–':'∑ '+counted(r));
  const measured=s.model_rounds?.length&&s.model_rounds.every(r=>counted(r)!=null);
  const input = s.prompt_tokens??(measured?'∑ '+s.model_rounds.reduce((sum,r)=>sum+counted(r),0):'–'), output = s.completion_tokens ?? s.predicted_n ?? '–';
  details.append(element('summary', [route || (receipts.length ? 'Leseprüfung' : labels[t.state]), s.route==='A'||s.learning?'ohne Modell':t.model,
    input + ' ein / ' + output + ' aus', s.finish || 'kein Abschlussgrund',
    (s.total_ms ?? '–') + ' ms', 'Diagnose'].join(' · ')));
  const prior = s.pairs ? history.filter(p => p.state === 'done' || (s.context_version===2 && p.state==='guarded')).slice(-s.pairs) : [];
  details.ontoggle = () => {
    if (!details.open || details.childElementCount > 1) return;
    const prompt = prior.map(p => 'Du\n' + p.question + '\n'+general.name+'\n' + (p.state==='guarded'?'[kein Antworttext übernommen]':p.answer));
    details.append(element('pre', [
      ...(s.progress?[ui.progressSent+' · '+s.progress.ms+' ms · '+s.progress.text]:[]),
      ...(s.guard_reason?['Schutzgrund · '+s.guard_reason]:[]),
      ...(s.memory_ms!=null||s.memory_unavailable?['Gedächtnis · '+(s.memory_ms??'–')+' ms · '+
        (s.memory_unavailable?'Abruf nicht verfügbar':(s.memory_count??0)+' Hinweise für den Modellkontext')]:[]),
      ...(s.memory_refs||[]).map(r=>(r.kind==='personal'?ui.memLabel38:r.kind==='house'?ui.memHouse:ui.memLabel39)+' · '+r.id+' · Revision '+r.revision),
      ...(s.catalog?['MCPHub · '+s.catalog.names+' verfügbar · '+s.catalog.ms+' ms · '+s.catalog.tools.join(', ')]:[]),
      ...(route?[route+' · '+s.route_reason+(s.route_initial!==s.route?' · begonnen mit '+s.route_initial:''),
        'Vorbereitung '+s.prepared_ms+' ms · davon Lesezeit '+(s.context_ms??0)+' ms']:[]),
      ...(s.evidence?['Belege '+JSON.stringify(s.evidence)]:[]),
      ...(s.orientation?[s.orientation]:s.orientation_omitted?['Kontextbudget · Hinweis entfallen']:[]),
      ...(s.omitted_rounds?['Kontextgrenze · '+s.omitted_rounds+' frühere Werkzeugrunden ausgelassen']:[]),
      ...(s.closure?['Abschluss ohne weitere Werkzeuge · '+s.closure]:[]),
      ...(s.model_rounds || []).flatMap((r,i) => [
        ...(r.headers_ms==null?[]:['Seit Aufruf · lokal gesendet '+r.sent_ms+' ms · HTTP-Antwortkopf '+r.headers_ms+' ms · erstes Fragment '+(r.first_ms??'–')+' ms']),
        'Modellrunde '+(i+1)+' · '+r.ms+' ms · '+inputCount(r)+' ein / '+(r.completion_tokens??r.predicted_n??'–')+' aus · Cache '+(r.cache_n??'–')+' · '+r.finish,
        ...(r.decisions?.length?
          r.decisions.map(d=>'Entscheidung '+d.id+' · '+d.name+' '+JSON.stringify(d.args)):
          r.rejected?[]:['Textantwort ohne Aufruf']),
        ...(r.reject_reason?['Prüfung · '+(r.reject_origin||'Core')+' · '+r.reject_reason+' · Index '+(r.reject_index??'–')]:r.rejected?['Entscheidung abgewiesen']:[]),
        ...(r.unverified?['Zurückgehalten · '+r.unverified+(r.discarded?' · neue Modellentscheidung':'')]:[])
      ]),
      ...(s.exchange || []).filter(m=>m.role==='tool').map(m=>'Rückgabe '+m.tool_call_id+' · '+m.content),
      ...(s.catalog_steps||[]).map(r=>r.method+' · '+r.ms+' ms (Verbindung '+(r.connect_ms??'–')+' ms)'),
      ...(s.learning?['Gedächtnis · '+s.learning.operation+' · '+s.learning.status+' · '+(s.learning.ms??0)+' ms',
        s.learning.status==='verified'?'Änderung rückgelesen · '+s.learning.operation_id:'Keine Änderung bestätigt']:
        s.basis==='switch'?[s.external_changes===1?'Schaltung durch Rücklesen bestätigt':
        s.actions.some(e=>e.reason==='WriteDenied')?'ioBroker verweigert das Schreiben':s.external_changes===0?'Kein Schaltbefehl gesendet':'Schaltwirkung ungeklärt']:s.external_changes===0?['Externe Änderungen durch Core-Werkzeuge: 0 · nur Lesezugriff',
        'Ausgeführte Leseaufrufe: '+s.actions.filter(e=>e.state==='executed').length+(s.partial?' · unvollständige Quellenlage':'')]:[]),
      ...(s.actions || []).map(e => new Date(e.at_ms).toLocaleTimeString('de-DE')+' '+(e.call_id||'')+' '+e.source+' '+(e.target||'')+' '+
        (e.kind==='invalid'?'Vorschlag abgewiesen':e.reason==='unknown_ref'?'Ungültige Referenz':phase[e.state])+' '+(e.tool || '')+' '+(e.read || '')+' · '+e.ms+' ms '+(e.sha256 || e.proof || '')+(e.redacted?' · Zugangsdaten geschützt':'')+
        (e.reason?' · '+(e.origin||'Daten')+' · '+e.reason:'')),
      ...(s.source_error?[ui.srcTitle+' · '+(s.source_error==='Denied'?ui.sourceDenied:ui.sourceOffline)]:[]),
      ...(s.restricted_catalog?[ui.srcManaged]:[]),
      'Auswahl        '+(s.route || 'Dialog')+' · Modellrunden '+(s.rounds ?? '–')+' · Werkzeuge '+(s.tool_ms ?? 0)+' ms',
      'Erster Text    ' + (s.visible_ms ?? '–') + ' ms',
      ...(s.route==='A'?[]:[
      'Erstes Modellfragment ' + (s.first_ms ?? '–') + ' ms',
      'Letzte Runde   ' + (s.predicted_per_second ?? '–') + ' Tokens/s',
      ...(measured&&s.prompt_tokens==null?[ui.mSumTokens]:[]),
      'Cache          ' + (s.cache_n ?? '–') + ' Tokens',
      'Kontext        ' + (s.context ?? '–') + ' Tokens',
      'Antwortlimit   ' + (s.limit ?? '–') + ' Tokens',
      'Verlauf        ' + (s.pairs ?? '–') + ' Paare · ' + (s.omitted ?? '–') + ' ausgelassen',
      'HTTP           ' + (s.http ?? '–'), 'Anfrage        ' + t.id,
      'Parameter      ' + JSON.stringify(s.sampling ?? {}), '',
      'Profil         ' + (s.profile ? 'Version ' + s.profile : 'Phase 1'),
      'Eingabebudget  ' + (s.budget ?? '–') + ' · ' + (s.basis === 'tokens' ? 'llama.cpp-Tokenmessung' : s.basis === 'window' ? 'Kontext minus Antwort' : s.basis === 'usage' ? 'Tokenmessung + Reserve' : 'Byte-Obergrenze'),
      'Prompt neu     ' + (s.prompt_n ?? '–')]), ...(s.rounds===0 ? ['Kein Modellaufruf'] : prompt), 'Du\n' + t.question,
      general.name+'\n' + t.answer].join('\n')));
    for (const ref of s.memory_refs||[]) {
      const link=element('button','Verwendeten Hinweis ansehen · '+ref.id.slice(0,8));
      link.type='button';
      link.onclick=async()=>{
        link.disabled=true;
        try {
          const item=await (await request('memory',{action:'evidence',id:ref.id,revision:ref.revision})).json();
          link.replaceWith(element('p',item.text));
        } catch {link.textContent='Hinweis geändert, gelöscht oder nicht verfügbar';}
      };
      details.append(link);
    }
  };
  answer.after(details);
  history.push(t);
}
function bottom() { $('feed').scrollTop = $('feed').scrollHeight; }
async function openChat(id) {
  if (loading) return;
  closeAdmin();
  if (typeof leaveLibrary==='function' && !leaveLibrary()) return;
  if (!$('voiceView').hidden) showVoice(false);
  toggle(false);
  lock(true);
  try {
    const row = id ? await (await request('chats/' + id)).json() : null;
    chat = id;
    history = [];
    $('turns').replaceChildren();
    $('empty').hidden = !!row;
    modelPicker(row?.model ?? info.defaultModel ?? info.models[0]?.id ?? '');
    for (const t of row?.turns || []) diagnose(t, append(t));
    $('question').value = '';
    list();
    modelInfo();
    bottom();
    if (history.at(-1)?.state === 'running') {
      statusText('Antwort läuft · Verlauf zum Aktualisieren erneut öffnen.');
      const id = history.at(-1).id;
      $('stop').hidden = false;
      $('stop').disabled = false;
      $('stop').onclick = () => stop(id);
    }
  } catch (e) { statusText(e.message); }
  finally { lock(false); }
}
function feedbackText(text='') {
  const box=$('feedback');
  box.hidden=!text;
  box.textContent=text;
}
async function stop(turn) {
  feedbackText();
  if(active===turn) stoppedTurn=turn;
  $('stop').disabled = true;
  try {
    const result = await (await request('stop', {turn})).json();
    if (!active) await openChat(chat);
    else if (result.stopped && turn === active) statusText('Abbruch angefordert …');
  } catch (e) { statusText(e.message); $('stop').disabled = false; }
}
let stoppedTurn=null;
form.onsubmit = async ev => {
  ev.preventDefault();
  const voice=ev.voice;
  const question = $('question').value.trim();
  if (loading || !question) return;
  const turn = crypto.randomUUID().replaceAll('-', '');
  const model = $('model').value;
  active = turn;
  lock(true);
  $('stop').onclick = () => stop(turn);
  const t = {id:turn, question, model, answer:''};
  let answer, view, done = false;
  statusText(general.name+ui.vdRespond);
  const feedback=setTimeout(async()=>{
    const waiting=()=>active===turn&&stoppedTurn!==turn&&!t.answer&&!done;
    if(!waiting())return;
    try {
      const {text}=await (await request('progress',{turn,source:voice?.id})).json();
      if(text&&waiting())feedbackText(text);
    } catch { /* Optional, independent of the answer stream. */ }
  },1200);
  try {
    const response = await request('ask', {chat, turn, model, question,voice, limit:+$('limit').value});
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let pending = '';
    while (true) {
      const result = await reader.read();
      if (result.done) break;
      pending += result.value;
      const lines = pending.split('\n');
      pending = lines.pop();
      for (const line of lines) {
        const msg = JSON.parse(line);
        if (msg.chat) {
          chat = msg.chat;
          $('stop').disabled = false;
          $('question').value = '';
          answer = append(t);
          view=streamView(answer);
          bottom();
        }
        if (msg.phase==='closing') statusText(general.name+ui.vdClosing);
        if (msg.action) {
          const a = msg.action;
          const progress = a.kind==='invalid' ? 'Vorschlag abgewiesen · kein Aufruf' : {
            requested:'Leseabfrage läuft · '+a.kind+' …',
            executed:a.source+' hat geantwortet. Ich prüfe die Daten …',
            confirmed:a.source+' · Rückgabe erhalten'
          }[a.state] || a.source+' · '+phase[a.state];
          statusText(progress);
          answer.previousElementSibling.querySelector('.scope').textContent =
            progress;
        }
        if (msg.delta) {
          if (!t.answer) {
            feedbackText();
            statusText(general.name+ui.vdRespond);
          }
          t.answer += msg.delta;
          view.add(msg.delta);
        }
        if (msg.state) {
          view?.finish();view=null;
          diagnose(Object.assign(t, msg), answer);
          statusText(msg.stats?.actions?.length && msg.state==='guarded' ? 'Abfrage nicht vollständig bestätigt' : labels[msg.state]);
          done = true;
          if(voice&&['done','limited'].includes(msg.state))window.voiceReply(voice,turn);
        }

      }
    }
    if (!done) throw new Error('Verbindung unterbrochen. Bitte Verlauf neu öffnen.');
  } catch (e) { statusText(e.message); }
  finally {
    view?.finish();
    clearTimeout(feedback);
    feedbackText();
    active = null;
    try { info = await (await request('info')).json(); list(); }
    catch { statusText('Verlauf nicht erreichbar.'); }
    lock(false);
    $('question').focus();
  }
};
$('question').onkeydown = e => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    form.requestSubmit();
  }
};
$('menu').onclick = () => toggle(!$('rail').classList.contains('open'));
$('logout').onclick = async () => {
  try {
    const r = await fetch('/logout', {method:'POST'});
    if (!r.ok) throw new Error();
    location.replace('/');
  } catch { statusText('Abmeldung fehlgeschlagen.'); }
};
window.addEventListener('pageshow', event => { if (event.persisted) location.reload(); });
$('new').onclick = () => openChat(null);
$('currentChat').onclick = () => {
  closeAdmin();
  if (!leaveLibrary()) return;
  toggle(false);
  showVoice(false);
  $('question').focus();
};
$('filter').oninput=()=>{searchSeq++;clearTimeout(searchTimer);searchTimer=setTimeout(list,150)};
$('model').onchange = modelInfo;
const areas = {'IDENTITY.md':'Identität','SOUL.md':'Umgangston','AGENTS.md':'Arbeitsweise',
  'USER.md':'Benutzer','ENVIRONMENT.md':'Umgebung'};
const panel = $('profile');
let profile, edited, pending = false;
const dirty = () => Object.keys(areas).some(k => profile.files[k] !== edited[k]);
function showFile() {
  $('draft').value = edited[$('file').value];
  $('draft').readOnly = profile.version !== profile.current;
  updateSize();
}
function updateSize() {
  const bytes = new TextEncoder().encode(Object.values(edited).join('')).length;
  $('size').textContent = bytes + ' / ' + profile.maximum + ' Bytes insgesamt';
  $('save').disabled = pending || bytes > profile.maximum || Object.values(edited).some(v => !v.trim())
      || (profile.version === profile.current && !dirty());
}
function waiting(value) {
  pending = value;
  for (const id of ['revision','file','draft','save','close']) $(id).disabled = value;
  if (!value && profile) updateSize();
}
async function loadProfile(version, message) {
  const data = await (await request(version ? 'profile/' + version : 'profile')).json();
  if (version && data.current !== profile.current) throw new Error('Profil wurde geändert. Bitte neu öffnen.');
  profile = data;
  edited = {...data.files};
  $('revision').replaceChildren(...data.versions.map(v => new Option(
    'Version ' + v + (v === data.current ? ' · aktiv' : ''), v)));
  $('revision').value = data.version;
  $('scope').textContent = data.scope;
  $('save').textContent = data.version === data.current ? 'Änderungen speichern' : 'Diese Version wiederherstellen';
  $('notice').textContent = message || (data.version === data.current ? '' : 'Vorschau · Wiederherstellen erzeugt eine neue Version aller fünf Dateien.');
  showFile();
}
$('file').replaceChildren(...Object.entries(areas).map(([k,v]) => new Option(v + ' · ' + k,k)));
$('file').onchange = showFile;
$('draft').oninput = () => {
  edited[$('file').value] = $('draft').value;
  $('notice').textContent = '';
  updateSize();
};
$('edit').onclick = async () => {
  if (pending || loading) return;
  waiting(true);
  try { await loadProfile(); panel.showModal(); }
  catch (e) { statusText(e.message); }
  finally { waiting(false); }
};
const discard = () => !dirty() || confirm('Ungespeicherte Änderungen verwerfen?');
$('revision').onchange = async () => {
  waiting(true);
  try { if (discard()) await loadProfile(+$('revision').value); }
  catch (e) { $('notice').textContent = e.message; }
  finally { $('revision').value = profile.version; waiting(false); }
};
$('save').onclick = async () => {
  if (profile.version !== profile.current && !confirm('Alle fünf Dateien auf diese Fassung zurücksetzen?')) return;
  waiting(true);
  try {
    const saved = await (await request('profile', {base:profile.current, files:edited})).json();
    await loadProfile(null, 'Version ' + saved.current + ' gespeichert. Die Änderung gilt ab der nächsten Nachricht.');
  } catch (e) { $('notice').textContent = e.message; }
  finally { waiting(false); }
};
panel.oncancel = e => { if (pending || !discard()) e.preventDefault(); };
$('close').onclick = () => { if (!pending && discard()) panel.close(); };
const stateNames={ready:'Bereit',pending:'Prüfung offen',off:'Deaktiviert',error:'Fehler'};
function fitConnections(){
  const bar=$('connections');
  bar.classList.remove('collapsed');
  const chips=Array.from(bar.querySelectorAll('button:not(.compactStatus)'));
  if(chips.length>1 && (chips.length>4 || chips.some(x=>x.offsetTop!==chips[0].offsetTop||x.scrollWidth>x.clientWidth||x.offsetWidth>bar.clientWidth-8)))
    bar.classList.add('collapsed');
}
new ResizeObserver(fitConnections).observe($('connections'));
$('settingsMenu').onclick=()=>toggle(!$('rail').classList.contains('open'));
function closeAdmin(){
  toggle(false);
  $('admin').hidden=true;
  document.body.classList.remove('settings');
  $('adminOpen').removeAttribute('aria-current');
}
function section(key){
  if(key==='connections')overview();
  if(['speech','satellites'].includes(key))window.voicePanel?.(key);
  for(const panel of document.querySelectorAll('#admin [data-page]'))panel.hidden=panel.dataset.page!==key;
  for(const button of $('sections').children){
    if(button.dataset.pageKey===key)button.setAttribute('aria-current','page');
    else button.removeAttribute('aria-current');
  }
  $('admin').scrollTop=0;
}
function openAdmin(id){
  if(leaveLibrary&&!leaveLibrary())return;
  if(!$('voiceView').hidden)showVoice(false);
  if(info?.member)id=null;
  toggle(false);
  $('admin').hidden=false;
  document.body.classList.add('settings');
  $('adminOpen').setAttribute('aria-current','page');
  section(id?'connections':'general');
  if(id){
    const row=$('sys-'+id);
    if(row){row.open=true;row.scrollIntoView({block:'nearest'})}
  }
}
$('adminOpen').onclick=()=>openAdmin();
async function accountsPanel(){
  const session=await (await request('session')).json();
  if(!session.admin){
    document.querySelector('[data-page-key="manage"]').hidden=true;
    return;
  }
  const dictionary=await (await fetch('/setup.json')).json();
  const panel=$('accounts');
  panel.hidden=false;
  async function list(change={}){
    const t=dictionary[general.language]||dictionary.de;
    $('accountsTitle').textContent=t.accounts;
    $('accountHint').textContent=t.hint;
    $('registrationLabel').textContent=t.registration;
    $('listingLabel').textContent=t.listing;
    $('listingHint').textContent=t.listHint;
    $('accountResult').textContent='';
    $('listing').disabled=$('registration').disabled=true;
    try{
      const state=await (await request('accounts',change)).json();
      if(state.problem){$('accountResult').textContent=t[state.problem]||t.denied;return}
      if(state.signout){location.assign('/');return}
      const form=$('accountForm');
      form.replaceChildren();form.hidden=true;
      const button=(key,fn)=>{
        const b=element('button',t[key]);b.type='button';b.onclick=fn;return b;
      };
      function edit(row,action){
        form.hidden=false;form.replaceChildren(element('strong',t[action+'Title']+(row?' · '+row.name:'')));
        const fields=element('div','','general');form.append(fields);
        function field(key,value,options){
          const label=element('label',t[key]);
          const input=document.createElement(options?'select':'input');
          if(options)for(const v of options)input.add(new Option(t[v],v));
          else if(key!=='user'){input.type='password';input.autocomplete='new-password'}
          input.value=value;label.append(input);fields.append(label);return input;
        }
        let name,role,rights,pw,again;
        if(action!=='reset'){
          name=field('user',row?.name||'');
          role=field('role',row?.admin?'admin':'member',['member','admin']);
          rights=field('deviceAccess',row?.devices||'control',['none','read','control']);
          role.onchange=()=>{rights.parentElement.hidden=role.value==='admin'};role.onchange();
          form.append(element('p',t.rightsHint));
        }
        if(action!=='edit'){pw=field('password','');again=field('again','')}
        const save=button('saveAccount',async()=>{
          if(pw&&(!pw.value||pw.value!==again.value)){$('accountResult').textContent=t.mismatch;return}
          save.disabled=true;
          try{await list({action,id:row?.id,name:name?.value,role:role?.value,devices:rights?.value,password:pw?.value})}
          finally{save.disabled=false}
        });
        form.append(save,button('cancelEdit',()=>{form.replaceChildren();form.hidden=true}));
        (name||pw).focus();
      }
      $('createUser').textContent='+ '+t.createTitle;
      $('createUser').onclick=()=>edit(null,'create');
      $('registration').checked=state.registration;
      $('listing').checked=state.listing;
      $('accountRows').replaceChildren();
      for(const row of state.users){
        const line=element('div','','userRow');
        const details=[row.name,row.admin?t.admin:t.member,t[row.status]];
        if(!row.admin)details.push(t[row.devices||'none']);
        line.append(element('strong',details.join(' · ')));
        const act=action=>list({action,id:row.id});
        if(row.status==='pending')line.append(button('allow',()=>act('active')),button('reject',()=>act('reject')));
        else{
          line.append(button('editTitle',()=>edit(row,'edit')),button('resetTitle',()=>edit(row,'reset')),
            row.status==='active'?button('block',()=>act('blocked')):button('allow',()=>act('active')),
            button('removeUser',()=>{
              const name=prompt(t.deleteHint.replace('{name}',()=>row.name));
              if(name===row.name)list({action:'delete',id:row.id,confirm:name});
              else if(name!==null)$('accountResult').textContent=t.confirmName;
            }));
        }
        $('accountRows').append(line);
      }
    }catch{ $('accountResult').textContent=t.offline; }
    finally{$('listing').disabled=$('registration').disabled=false}
  }
  $('registration').onchange=()=>list({action:'registration',open:$('registration').checked});
  $('listing').onchange=()=>list({action:'listing',open:$('listing').checked});
  $('admin').addEventListener('languagechange',()=>list());
  panel.ontoggle=()=>{if(panel.open)list()};
  $('adminOpen').addEventListener('click',()=>list());
  await list();
}
$('example').onclick=async()=>{
  try{$('exampleAnswer').textContent=general.language==='en'?ui.sampleAnswer:(await (await request('example')).json()).answer}
  catch{$('exampleAnswer').textContent=ui.offline}
};
$('adminBack').onclick=()=>closeAdmin();
$('adminTools').addEventListener('click',e=>{if(e.target.closest('button'))closeAdmin()},true);
function drawSettings(data,fill=false){
  general=data.general;
  const me=data.personal;
  ui=data.labels.ui;
  for(const key of ['question','vSend','memHint7'])if(ui[key])ui[key]=ui[key].replace('James',()=>general.name);
  Object.assign(brokerLabels,data.labels.broker);
  if(fill){
    document.documentElement.lang=general.language;
    for(const node of document.querySelectorAll('[data-mem-attr]'))node.setAttribute(node.dataset.memAttr,ui[node.dataset.memKey]);
    for(const k of ['new','adminOpen','adminTitle','adminBack','openHelp','logout','send','stop','saveSettings','localLabel','edit','menu'])$(k).textContent=ui[k];
    for(const k of ['question','filter'])$(k).placeholder=ui[k];
    for(const k of Object.keys(stateNames))stateNames[k]=ui[k];
    for(const el of document.querySelectorAll('[data-broker]'))el.textContent=brokerLabels[el.dataset.broker];
    const set=(sel,s)=>document.querySelector(sel).textContent=s;
    set('#empty h1',ui.title);set('#empty p',ui.intro);set('.railGroup',ui.heading);
    $('conversations').querySelector('summary').firstChild.textContent=ui.chats;
    for(const node of document.querySelectorAll('[data-ui]'))node.textContent=ui[node.dataset.ui];
    for(const pane of document.querySelectorAll('#admin [data-page]')){
      const key=pane.dataset.page;
      let btn=$('sections').querySelector('[data-page-key="'+key+'"]');
      if(!btn){
        btn=element('button','');btn.dataset.pageKey=key;btn.onclick=()=>section(key);
        $('sections').append(btn);
      }
      btn.textContent=ui[key];
      btn.hidden=!!me&&!me.admin&&key!=='general';
    }
    $('admin').dispatchEvent(new Event('languagechange'));
    $('connections').parentElement.lastChild.textContent=ui.shortcuts;
    if(info)modelPicker($('model').value);
  }
  if(fill){
    $('assistantName').value=general.name;
    $('language').value=me?.defaultLanguage||general.language;
    $('myPreferences').hidden=!me;
    if(me){
      $('myIdentity').textContent=me.name+' · '+(me.admin?ui.roleAdmin:ui.roleMember);
      $('myAccess').textContent=ui['access_'+me.devices];
      $('myLanguage').options[0].textContent=ui.inheritLanguage+' · '+(me.defaultLanguage==='en'?'English':'Deutsch');
      $('myLanguage').value=me.language||'';
      $('installation').hidden=$('adminTools').hidden=!me.admin;
      $('sections').hidden=!me.admin;
    }
    const zones=new Set(['UTC',general.zone,...(Intl.supportedValuesOf?.('timeZone')||[])]);
    $('zone').replaceChildren(...Array.from(zones,z=>new Option(z,z)));
    $('zone').value=general.zone;
  }
  systemItems=data.items;
  $('connections').replaceChildren();
  const counts={ready:0,error:0,pending:0,off:0};
  const first={};
  for(const entry of data.items){
    const stale=(!entry.at || Date.now()-Date.parse(entry.at)>300000) && entry.state==='ready';
    const state=stale?'pending':entry.state;
    const title=entry.label+' · '+(stale?ui.recheck:stateNames[state]);
    counts[state]++;
    first[state]??=entry.key;
    const short={db:entry.label==='PostgreSQL'?'PostgreSQL':'SQLite',io:'ioBroker',voice:'Sprache',inventory:'Geräte'}[entry.key]||entry.label;
    const badge=element('button',short+' · '+stateNames[state],'signal '+state);
    badge.title=title;
    badge.onclick=()=>openAdmin(entry.key);
    $('connections').append(badge);
  }
  drawDirectory();
  if(data.items.length>1){
    const order=['error','pending','ready','off'].filter(k=>counts[k]);
    const brief=order.map(k=>counts[k]+' '+stateNames[k].toLowerCase()).join(' · ');
    const summary=element('button',brief,'signal compactStatus '+order[0]);
    summary.setAttribute('aria-label',ui.connections+' · '+brief);
    summary.onclick=()=>openAdmin(first[order[0]]);
    $('connections').append(summary);
  }
  fitConnections();
}
$('savePersonal').onclick=async()=>{
  $('savePersonal').disabled=true;
  try{
    const result=await request('personal',{language:$('myLanguage').value||null});
    drawSettings(await result.json(),true);
    $('personalResult').textContent=ui.saved;
  }catch(e){$('personalResult').textContent=ui.saveIssue}
  finally{$('savePersonal').disabled=false}
};
$('saveSettings').onclick=async()=>{
  try{
    const body={name:$('assistantName').value,language:$('language').value,zone:$('zone').value};
    drawSettings(await (await request('settings',body)).json(),true);
    $('settingsResult').textContent=ui.saved;
  }catch(e){$('settingsResult').textContent=ui.saveIssue}
};
const directory=new Map(),connectionChecks=new Map();
let activeEditor=null,systemItems=[],ioConfig={},dbView={},mcpView=[];
function overview(){
  activeEditor=null;
  $('connectionHome').hidden=false;$('connectionTypes').hidden=true;$('connectionEditor').hidden=true;
  $('connectionAdd').setAttribute('aria-expanded','false');
  for(const key of ['dbPass','ioPassword','srcKey'])$(key).value='';
  drawDirectory();
}
function editConnection(kind,item){
  const adapter=directory.get(kind);
  if(!adapter)return;
  activeEditor=kind;
  $('connectionHome').hidden=true;$('connectionEditor').hidden=false;
  for(const row of directory.values())$(row.panel).hidden=row.panel!==adapter.panel;
  $('connectionHeading').textContent=adapter.title()+' · '+(item?ui.connEdit:ui.connAdd);
  adapter.edit(item);
  $('admin').scrollTop=0;
}
function drawDirectory(){
  if(!directory.size)return;
  $('systems').replaceChildren();$('services').replaceChildren();$('typeButtons').replaceChildren();
  for(const [kind,a] of directory){
    if(!a.singleton||!a.items().length){
      const add=element('button',a.title());add.dataset.kind=kind;add.onclick=()=>editConnection(kind);
      $('typeButtons').append(add);
    }
    const items=a.items();
    if(!items.length)continue;
    const target=$(a.database?'systems':'services');
    if(!a.database)target.append(element('h4',a.title()));
    for(const entry of items){
      const id=kind+'-'+entry.id;
      const check=connectionChecks.get(id)||entry.check;
      const state=check?.state==='ready'&&(!check.at||Date.now()-new Date(check.at).getTime()>300000)?'pending':check?.state||'pending';
      const card=settingsCard(entry.name||a.title(),entry.summary,state);
      card.dataset.kind=kind;card.id=entry.active?'sys-db':kind==='io'?'sys-io':'profile-'+id;
      card.append(element('p',(entry.active?entry.name:a.title())+' · '+entry.detail,'scope'));
      const stamp=element('small',check?.at?ui.checkedLabel+' · '+new Date(check.at).toLocaleString(document.documentElement.lang):ui.unchecked,'checkStamp');
      const note=element('p',check?.message||'','connectionResult');note.setAttribute('role','status');
      const actions=element('div','','connectionActions');
      const button=(label,fn,key)=>{
        const b=element('button',label);b.dataset.action=key;b.onclick=fn;actions.append(b);
      };
      button(ui.check,async()=>{
        for(const b of actions.children)b.disabled=true;
        note.textContent=brokerLabels.checking;
        let result;
        try{result=await a.check(entry)}catch{result={state:'error',message:ui.sourceOffline}}
        connectionChecks.set(id,{...result,at:Date.now()});drawDirectory();
        const refreshed=$(card.id);if(refreshed)refreshed.open=true;
      },'check');
      if(!entry.active){
        button(ui.connEdit,()=>editConnection(kind,entry),'edit');
        button(ui.connRemove,async()=>{
          if(!confirm(a.confirm()))return;
          try{await a.remove(entry);connectionChecks.delete(id);drawDirectory()}
          catch{$('connStatus').textContent=ui.connError}
        },'remove');
      }
      card.append(stamp,note,actions);
      if(kind==='io'){
        const helper=element('details','');
        companionPanel(helper);
        card.append(helper);
      }
      target.append(card);
    }
  }
  $('connEmpty').hidden=!!$('services').children.length;
}
$('connectionAdd').onclick=()=>{
  const area=$('connectionTypes');area.hidden=!area.hidden;
  $('connectionAdd').setAttribute('aria-expanded',String(!area.hidden));
};
$('connectionBack').onclick=overview;
function companionPanel(helper){
  helper.className='companion';
  helper.append(element('summary',ui.ioHelper));
  let binding='',current='',busy=false,active='simple',alternate=null;
  const mode=element('select'),port=element('input'),portLabel=element('label',ui.port),
    type=element('label',ui.interface);
  port.type='number';port.min=1;port.max=65535;portLabel.append(port);type.append(mode);
  mode.add(new Option(ui.follow,'follow'));mode.add(new Option(ui.webSocket,'ws'));mode.add(new Option(ui.simpleApi,'simple'));
  function choose(){
    portLabel.hidden=mode.value==='follow'||mode.value===active;
    port.disabled=!!alternate;
    port.value=alternate||(mode.value==='ws'?8082:8087);
  }
  mode.onchange=choose;
  const area=element('div','','helperBody'),help=element('button','i','helperInfo'),
    guide=element('ol'),heading=element('div','','helperActions'),path=element('input'),
    enable=element('input'),label=element('label',ui.helperPath),switcher=element('label','','choice'),
    status=element('p','','helperState'),preview=element('details'),code=element('textarea'),
    buttons=element('div','','helperActions'),version=element('strong'),mapping=element('details');
  help.type='button';help.title=ui.helperGuide;help.setAttribute('aria-label',ui.helperGuide);
  guide.hidden=true;help.setAttribute('aria-expanded','false');
  for(const k of ['wsGuide','simpleGuide','helperStep1','helperStep2','helperStep3','helperStep4'])guide.append(element('li',ui[k]));
  help.onclick=()=>{guide.hidden=!guide.hidden;help.setAttribute('aria-expanded',String(!guide.hidden))};
  heading.append(version,help);
  path.autocomplete='off';label.append(path);enable.type='checkbox';switcher.append(enable,element('span',ui.helperEnable));
  code.readOnly=true;code.rows=10;code.spellcheck=false;code.setAttribute('aria-label',ui.helperShow);
  preview.append(element('summary',ui.helperShow),code);
  status.setAttribute('role','status');
  const button=(key,fn)=>{const b=element('button',ui[key]);b.type='button';b.onclick=fn;buttons.append(b);return b};
  const make=element('button',ui.generate);
  make.onclick=async()=>{if(await refresh())preview.open=true};
  button('helperCopy',async()=>{if(!await refresh())return;
    try{await navigator.clipboard.writeText(code.value);status.textContent=ui.helperCopied}
    catch{preview.open=true;code.select();status.textContent=ui.helperManual}});
  button('helperDownload',async()=>{if(!await refresh())return;
    const link=element('a');link.download='james-cortex-status.js';
    link.href=URL.createObjectURL(new Blob([code.value],{type:'text/javascript'}));link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),1000)});
  button('connSave',()=>{if(!enable.checked||confirm(ui.helperConfirm))send('save')});
  button('helperRefresh',()=>send('view'));
  area.append(heading,guide,element('p',ui.helperIntro),type,portLabel,label,make,preview,switcher,buttons,status,mapping);
  helper.append(area);
  function refresh(){return current===path.value.trim()&&code.value?true:send('preview')}
  path.oninput=()=>{code.value='';enable.checked=false;status.textContent=ui.helperPending};
  path.onchange=()=>{if(!code.value)preview.open=false};
  async function send(action){
    if(busy)return false;
    busy=true;
    const controls=[path,enable,mode,make,...buttons.children];controls.forEach(b=>b.disabled=true);
    try{
      const data=await(await request('companion',{action,binding,...(action==='view'?{}:{path:path.value.trim(),mode:mode.value,port:Number(port.value),enable:enable.checked})})).json();
      if(!data.code)throw Error();
      current=path.value=data.path;code.value=data.code;binding=data.binding;
      version.textContent=ui.helperVersion+' '+data.version;
      if(action!=='preview'){
        active=data.active||'simple';alternate=data.alternate;
        mode.options[0].textContent=ui.follow+' · '+(active==='simple'?'Simple-API':'WebSocket');
        mode.value=data.mode||'follow';choose();
        if(!alternate&&data.port&&!portLabel.hidden)port.value=data.port;
        enable.checked=data.enabled;
        status.textContent=[action==='save'?ui.saved:'',data.enabled?(ui[data.result]||ui.pending):ui.off,
          data.sent?new Date(data.sent).toLocaleString(document.documentElement.lang):''].filter(Boolean).join(' · ');
        mapping.replaceChildren(element('summary',ui.helperMap));
        for(const row of data.links)mapping.append(element('p',row.key+' · '+row.kind+' · '+stateNames[row.status]+
          (row.approved!=null?' · '+row.approved+' '+ui.connOf+' '+(row.available??'–'):'')+(row.label?' · '+row.label:'')));
      }
      return true;
    }catch{status.textContent=ui.helperFail;return false}
    finally{controls.forEach(b=>b.disabled=false);busy=false}
  }
  helper.ontoggle=()=>{if(helper.open&&!binding)send('view')};
}

function databasePanel(){
  const fields={name:'dbName',purpose:'dbPurpose',host:'dbHost',port:'dbPort',database:'dbDatabase',user:'dbUser',password:'dbPass',pem:'dbCA'};
  let editing={},ticket='',generation=0;
  const api=async d=>(await request('databases',d)).json();
  const report=r=>[...(r.steps||[]).map(k=>ui[k]),r.problem?ui[r.problem+'Error']||ui[r.problem]||ui.dbInvalid:''].filter(Boolean).join(' · ');
  function invalidate(){generation++;ticket='';$('dbSave').disabled=true;$('dbOutput').textContent=''}
  for(const id of [...Object.values(fields),'dbClear'])$(id).oninput=invalidate;
  const data=d=>({id:d.id||'',revision:d.revision||''});
  directory.set('db',{database:true,panel:'databasePanel',title:()=>ui.database+' · PostgreSQL',
    items:()=>{
      const main=systemItems.find(x=>x.key==='db'),active=dbView.active||{};
      return [{id:'active',active:true,name:active.host?'PostgreSQL':main?.label||'SQLite',
        summary:ui.dbActive,detail:(active.host?active.host+':'+active.port+' / '+active.database+' · ':'')+ui.dbFixed,
        check:main&&{state:main.state,message:main.steps.join(' · '),at:main.at}},
        ...(dbView.profiles||[]).map(x=>({...x,summary:'PostgreSQL · '+(x.purpose||ui.dbInactive),
          detail:ui.dbInactive+' · '+x.host+':'+x.port+' / '+x.database}))];
    },
    check:async x=>{const r=await api({...data(x),action:'check'});return {state:r.ok?'ready':'error',message:report(r)}},
    confirm:()=>ui.dbConfirm,
    remove:async x=>{const r=await api({...data(x),action:'remove'});if(!r.profiles)throw Error();dbView=r},
    edit:x=>{
      editing=x||{port:5432};invalidate();
      for(const [k,id] of Object.entries(fields))$(id).value=editing[k]||'';
      $('dbPass').placeholder=x?brokerLabels.saved:'';$('dbClear').checked=false;
      $('dbClear').parentElement.hidden=!x?.customCA;
    }
  });
  async function send(action){
    const d={action,...data(editing),ticket},g=generation;
    if(action==='probe'){
      for(const [k,id] of Object.entries(fields))d[k]=$(id).value;
      d.clearCA=$('dbClear').checked;
    }
    $('dbProbe').disabled=$('dbSave').disabled=true;$('dbOutput').textContent=brokerLabels.checking;
    try{
      const r=await api(d);
      if(r.profiles){
        dbView=r;connectionChecks.delete('db-'+editing.id);
        if(g===generation&&activeEditor==='db')overview();else drawDirectory();
        return;
      }
      if(g!==generation)return;
      ticket=r.ticket||'';$('dbOutput').textContent=report(r);
      $('dbSave').disabled=!ticket;
    }catch{$('dbOutput').textContent=ui.connError}
    finally{$('dbProbe').disabled=false}
  }
  $('dbProbe').onclick=()=>send('probe');$('dbSave').onclick=()=>send('save');
  api({action:'view'}).then(d=>{dbView=d;drawDirectory()}).catch(()=>{$('connStatus').textContent=ui.connError});
}

function sourcePanel(){
  const panel=$('sourcesPanel'),status=$('srcStatus'),list=$('srcServer'),tools=$('srcTools'),
    picker=$('srcFunction'),out=$('srcOutput'),fields=['srcKind','srcName','srcURL','srcKey','srcCA','srcClear'];
  let config={},servers=[],ticket='',busy=false,details=[],managed=false,readArgs;
  const checked=()=>Array.from(tools.querySelectorAll('.sourceCard input[type=checkbox]:checked:not(:disabled)'),el=>el.value);
  const invalidate=()=>{
    ticket='';details=[];$('srcChoices').hidden=$('srcTester').hidden=true;
    tools.replaceChildren();out.textContent=status.textContent='';
  };
  function show(){
    list.replaceChildren(...servers.map(s=>new Option(s.name+' · '+s.url,s.id)),new Option(ui.srcNew,''));
    list.value=config.id||'';
    $('srcCurrent').textContent=config.url?[ui.srcActive,config.shared?ui.srcShared:ui.srcPrivate,
      String(config.tools.length),config.authenticated?ui.srcSavedKey:'',managed?ui.srcManaged:''].filter(Boolean).join(' · '):ui.srcUnset;
    $('srcRemove').hidden=!config.id;
  }
  function select(id){
    invalidate();config=servers.find(s=>s.id===id)||{id:'',revision:'',tools:[]};
    $('srcKind').value=config.kind||'mcp';$('srcName').value=config.name||'';$('srcURL').value=config.url||'';
    $('srcKey').value=$('srcCA').value='';$('srcClear').checked=false;show();
  }
  function inputs(parent,schema){
    const getters=[];
    for(const [name,field] of Object.entries(schema.properties||{})){
      const required=(schema.required||[]).includes(name);
      const label=element(field.type==='object'?'fieldset':'label');
      label.append(element(field.type==='object'?'legend':'span',name+(required?' *':'')+(field.description?' · '+field.description:'')));
      parent.append(label);
      if(field.type==='object'){
        const sub=inputs(label,field);
        getters.push(()=>[name,sub()]);continue;
      }
      const choices=field.enum||(field.type==='boolean'?[true,false]:null);
      const node=element(choices?'select':'input');
      if(choices){
        node.add(new Option(ui.srcSelect,''));
        choices.forEach((v,i)=>node.add(new Option(String(v),String(i))));
      }else if(['integer','number'].includes(field.type)){
        node.type='number';node.step=field.type==='integer'?'1':'any';
        if(field.minimum!=null)node.min=field.minimum;
        if(field.maximum!=null)node.max=field.maximum;
      }else if(field.type==='array')node.placeholder='A, B, C';
      node.autocomplete='off';label.append(node);
      const convert=(v,type)=>['number','integer'].includes(type)?Number(v):v;
      getters.push(()=>{
        if(!node.value){if(required)throw Error();return [name,undefined]}
        if(!node.checkValidity())throw Error();
        return [name,choices?choices[Number(node.value)]:field.type==='array'?
          node.value.split(',').map(v=>convert(v.trim(),field.items?.type)):convert(node.value,field.type)];
      });
    }
    if(!getters.length)parent.append(element('p',ui.srcNoArgs));
    return ()=>Object.fromEntries(getters.map(fn=>fn()).filter(pair=>pair[1]!==undefined));
  }
  function args(){
    out.textContent='';$('srcArgs').replaceChildren();
    const item=details.find(t=>t.name===picker.value&&t.saved);
    if(item)readArgs=inputs($('srcArgs'),item.schema);
  }
  function render(){
    tools.replaceChildren();picker.replaceChildren();
    const groups=new Map(),names=$('srcGroupNames');
    names.replaceChildren();
    for(const t of details){
      const group=t.group||t.origin||(t.prefix?ui.srcPrefix+' · '+t.prefix:ui.srcUngrouped);
      if(!groups.has(group)){
        const block=element('details'),summary=element('summary'),grid=element('div','','sourceGrid');
        block.open=groups.size===0;block.append(summary,grid);tools.append(block);
        groups.set(group,{summary,grid,items:[]});
        if(t.group||t.origin)names.append(new Option(t.group||t.origin));
      }
      const section=groups.get(group);
      const card=element('div','','sourceCard'),label=element('label','',t.enabled?'choice':'choice locked'),
        box=document.createElement('input');
      box.type='checkbox';box.value=t.name;box.checked=t.saved;box.disabled=!t.enabled||!ticket;
      const body=element('span','');
      body.append(element('strong',t.title||t.name));
      if(t.title)body.append(element('small',t.name));
      body.append(element('small',t.description||ui.srcNoDesc));
      if(!t.enabled)body.append(element('small',ui.srcLocked));
      label.append(box,body);card.append(label);
      section.items.push(box);section.grid.append(card);
      if(t.saved)picker.add(new Option(t.title?t.title+' · '+t.name:t.name,t.name));
      const edit=element('details');
      edit.append(element('summary',ui.srcEdit));
      if(t.origin)edit.append(element('small',ui.srcFrom+' · '+t.origin));
      for(const field of ['title','group']){
        const cap=element('label',field==='title'?ui.srcLabel:ui.srcGroup),input=element('input');
        input.value=t[field]||'';input.placeholder=field==='title'?t.name:t.origin||t.prefix||ui.srcUngrouped;
        input.disabled=!ticket;input.dataset.field=field;
        if(field==='group')input.setAttribute('list','srcGroupNames');
        input.oninput=()=>{t[field]=input.value};
        cap.append(input);edit.append(cap);
      }
      card.append(edit);
    }
    for(const [name,section] of groups){
      const toggle=element('input'),label=element('label','','choice');
      toggle.type='checkbox';toggle.className='srcBulk';
      label.append(toggle,element('span',ui.connGroup));section.grid.before(label);
      const eligible=section.items.filter(el=>!el.disabled);
      toggle.disabled=!eligible.length;
      const update=()=>{
        const count=section.items.filter(el=>el.checked).length;
        section.summary.textContent=name+' · '+count+' '+ui.connOf+' '+section.items.length;
        toggle.checked=eligible.length>0&&eligible.every(el=>el.checked);
        toggle.indeterminate=!toggle.checked&&eligible.some(el=>el.checked);
      };
      toggle.onchange=()=>{for(const box of eligible)box.checked=toggle.checked;update()};
      update();for(const box of section.items)box.onchange=update;
    }
    $('srcChoices').hidden=!details.length;$('srcTester').hidden=!picker.options.length;
    $('srcShare').checked=!!config.shared&&config.url===$('srcURL').value.trim();args();
  }
  async function send(action){
    if(busy)return;
    const d={action,id:config.id||'',revision:config.revision||''};
    if(action==='probe'){
      invalidate();Object.assign(d,{kind:$('srcKind').value,name:$('srcName').value.trim(),url:$('srcURL').value.trim(),
        token:$('srcKey').value,ca:$('srcCA').value,clear:$('srcClear').checked});
    }
    if(action==='save')Object.assign(d,{ticket,tools:checked(),labels:Object.fromEntries(details.map(t=>[t.name,{title:t.title,group:t.group}])),shared:$('srcShare').checked});
    if(action==='remove'&&!confirm(ui.srcConfirm))return;
    if(action==='test'){
      out.textContent='';
      try{d.tool=picker.value;d.args=readArgs()}catch{status.textContent=ui.srcArgsError;return}
    }
    busy=true;status.textContent=ui.srcWait;
    const controls=Array.from(panel.querySelectorAll('input:enabled,textarea:enabled,button:enabled,select:enabled'));
    for(const el of controls)el.disabled=true;
    try{
      const data=await (await request('sources',d)).json();
      if(data.problem){status.textContent=ui[data.problem]||ui.sourceInvalid;return}
      if(action==='test'){
        status.textContent=ui.srcTestReady+' · '+data.ms+' ms';
        out.textContent=JSON.stringify(data.result,null,2);return;
      }
      if(action==='probe'){
        ticket=data.ticket;details=data.details.map(t=>({...t,...(config.url===d.url?config.labels?.[t.name]:null)}));render();
        status.textContent=data.choices.length?ui.srcCheckOK+' · '+data.choices.length:ui.srcEmpty;
      }else{
        const prior=details;
        servers=data.servers;managed=data.managed;select(data.id);
        if(action==='save')connectionChecks.set(config.kind+'-'+config.id,{state:'ready',at:Date.now(),message:ui.srcCheckOK});
        drawDirectory();if(action==='remove')overview();
        if(action==='save'){
          details=prior.map(t=>({...t,saved:config.tools.includes(t.name)}));render();
          for(const input of tools.querySelectorAll('input'))input.disabled=true;
          $('srcShare').disabled=true;
        }
        if(action!=='view')status.textContent=ui.saved;
      }
    }catch{status.textContent=ui.sourceOffline}
    finally{
      busy=false;for(const el of controls)el.disabled=false;
      $('srcShare').disabled=!ticket;
      $('srcSave').disabled=!ticket;
    }
  }
  for(const id of fields)$(id).oninput=invalidate;

  tools.onchange=()=>{$('srcSave').disabled=!ticket;$('srcTester').hidden=true};
  picker.onchange=args;
  for(const action of ['Probe','Save','Remove','Test'])$('src'+action).onclick=()=>send(action.toLowerCase());
  $('admin').addEventListener('languagechange',()=>{show();invalidate()});
  for(const kind of ['hub','mcp']){
    directory.set(kind,{panel:'sourcesPanel',title:()=>kind==='hub'?ui.srcHub:ui.srcDirect,
      items:()=>servers.filter(s=>(s.kind||'mcp')===kind).map(s=>({...s,summary:(s.total!=null?
          s.tools.length+' '+ui.connOf+' '+s.total:s.tools.length)+' '+ui.connTools,
          detail:s.url+' · '+(s.shared?ui.srcShared:ui.srcPrivate)})),
      edit:item=>{
        select(item?.id||'');$('srcKind').value=kind;
        if(item)send('probe');else $('srcName').focus();
      },
      check:async x=>{
        const r=await (await request('sources',{action:'probe',id:x.id,revision:x.revision,name:x.name,url:x.url,kind})).json();
        if(r.problem)return {state:'error',message:ui[r.problem]||ui.sourceInvalid};
        const saved=r.details.filter(t=>t.saved).length;
        x=servers.find(s=>s.id===x.id);x.total=r.details.length;
        return {state:saved===x.tools.length?'ready':'error',message:saved+' '+ui.connOf+' '+r.details.length+' '+ui.connTools+
          (saved===x.tools.length?'':' · '+ui.sourceDenied)};
      },
      confirm:()=>ui.srcConfirm,
      remove:async x=>{
        const r=await (await request('sources',{action:'remove',id:x.id,revision:x.revision})).json();
        if(!r.servers)throw Error();servers=r.servers;select(r.id);
      }
    });
  }
  send('view');
}
function brokerPanel(){
  const t=brokerLabels,form=$('ioForm'),select=$('category'),input=$('ioExpected'),out=$('brokerResult');
  let saved={},ticket='',cats=[],busy=false;
  const clear=()=>{$('mapped').replaceChildren();$('applyPoints').hidden=true};
  function valid(){
    const key=input.value.trim();
    $('connect').disabled=busy||!ticket||!cats.includes(key);
    $('chooseCategory').disabled=busy||!cats.length;
  }
  function invalidate(){
    ticket='';cats=[];clear();select.replaceChildren();expand(false);valid();
    out.textContent='';
  }
  const auth=$('ioAuth'),choose=$('chooseCategory');
  function expand(open){
    select.hidden=!open;choose.setAttribute('aria-expanded',String(open));
  }
  choose.onclick=()=>expand(select.hidden);
  input.onkeydown=e=>{
    if(e.key==='ArrowDown'&&cats.length){e.preventDefault();expand(true);select.firstElementChild.focus()}
  };
  select.parentElement.addEventListener('keydown',e=>{if(e.key==='Escape'){expand(false);input.focus()}});
  const transport=$('ioTransport'),consent=$('ioAllowAdmin');
  const portFor=()=>({ws:8082,standalone:8084,socketio:8082,simple:8087})[transport.value];
  consent.onchange=invalidate;
  function portHint(){
    $('ioAddress').placeholder='https://iobroker.example:'+portFor();
  }
  transport.onchange=()=>{
    invalidate();portHint();
    if(saved.address){
      const addr=new URL(saved.address);
      if(transport.value!==(saved.transport||'simple'))addr.port=saved.alternate||portFor();
      $('ioAddress').value=addr.origin;
    }
    credentials();
  };
  $('ioTransportInfo').onclick=()=>{
    const h=$('ioTransportHelp');h.hidden=!h.hidden;$('ioTransportInfo').setAttribute('aria-expanded',String(!h.hidden));
  };
  function credentials(){
    consent.checked=false;
    $('ioPrivilege').hidden=auth.checked&&$('ioUser').value.trim().toLowerCase()!=='admin';
    $('ioWarning').textContent=auth.checked?t.adminNotice:t.defaultNotice;
    $('credentials').hidden=!auth.checked;
    if(!auth.checked)$('ioPassword').value='';
    $('ioCert').hidden=/^http:\/\//i.test($('ioAddress').value.trim());
  }
  auth.onchange=()=>{invalidate();credentials()};
  function show(c){
    saved=c;invalidate();
    $('editIO').textContent=t.edit;
    $('editIO').hidden=true;
    $('removeIO').hidden=!c.address;
    $('ioSummary').textContent=c.address?[c.address,c.category].join(' · '):t.unconfigured;
    form.hidden=!!c.address;
    transport.value=c.address?(c.transport||'simple'):'ws';portHint();
    $('ioTransportHelp').hidden=true;$('ioTransportInfo').setAttribute('aria-expanded','false');
    $('ioTransportInfo').setAttribute('aria-label',ui.helperGuide);
    $('ioAddress').value=c.address||'';
    $('ioContext').checked=c.context_enabled===true;
    auth.checked=c.authenticate!==false;
    $('ioUser').value=c.user||'';
    $('ioPassword').value='';
    credentials();
    $('ioPassword').placeholder=c.address?t.saved:'';
    $('ioPem').value=c.pem||'';
    input.value=c.category||'enum.james';
    $('cancelIO').hidden=!c.address;
    choose.setAttribute('aria-label',t.choose);
    $('categoryInfo').setAttribute('aria-label',t.how);
  }
  function render(rows){
    clear();
    for(const p of rows){
      const li=element('li',p.id+' · '+p.role+' · '+(p.assigned?t.assigned:t.inbox));
      if(p.target!==p.id)li.append(element('small',' → '+p.target));
      $('mapped').append(li);
    }
    $('applyPoints').hidden=!rows.length;
  }
  async function send(payload){
    if(busy)return;
    busy=true;out.textContent=t.checking;out.className='';
    const controls=[...$('brokerPanel').querySelectorAll('button,input,textarea,select')].filter(el=>!el.disabled);
    controls.forEach(el=>el.disabled=true);
    try{
      const result=await (await request('broker',payload)).json();
      if(result.config){show(result.config);connectionChecks.delete('io-io');drawDirectory();if(payload.action==='save'||payload.action==='remove')overview()}
      if(result.categories){
        cats=result.categories;ticket=result.ticket;
        select.replaceChildren(...cats.map(c=>{
          const b=element('button',c);b.type='button';
          b.onclick=()=>{input.value=c;input.oninput();input.focus()};
          return b;
        }));
        expand(!cats.includes(input.value.trim())&&!!cats.length);
      }
      if(result.points)render(result.points);
      if(result.settings)drawSettings(result.settings);
      out.textContent=result.message||'';
      out.className=result.error?'error':'';
      if(payload.action==='preview'&&result.points)$('mapped').scrollIntoView({block:'nearest'});
    }catch{out.className='error';out.textContent=t.failed}
    finally{
      controls.forEach(el=>el.disabled=false);busy=false;valid();
    }
  }
  for(const key of ['ioAddress','ioUser','ioPem','ioPassword'])$(key).oninput=()=>{invalidate();credentials()};
  input.oninput=()=>{
    clear();valid();expand(false);
    out.textContent=ticket&&!cats.includes(input.value.trim())?t.missing:'';
  };
  $('discover').onclick=()=>{
    const address=$('ioAddress').value.trim();
    const acceptHttp=/^http:\/\//i.test(address);
    if(!$('ioPrivilege').hidden&&!consent.checked){
      out.textContent=$('ioWarning').textContent;out.className='error';return;
    }
    if(acceptHttp&&!confirm(t.httpWarn))return;
    const login=auth.checked?{user:$('ioUser').value.trim(),password:$('ioPassword').value}:{};
    $('ioPassword').value='';
    invalidate();
    const reuse=!!(saved.address&&transport.value!==(saved.transport||'simple')&&auth.checked&&!login.password&&!saved.alternate);
    if(reuse&&!confirm(ui.reuse+' '+address))return;
    send({action:'discover',transport:transport.value,reuse,address,allow_admin:!$('ioPrivilege').hidden&&consent.checked,authenticate:auth.checked,acceptHttp,...login,expected:input.value.trim(),pem:$('ioPem').value});
  };
  $('connect').onclick=()=>{clear();send({action:'preview',ticket,category:input.value.trim()})};
  $('applyPoints').onclick=()=>send({action:'save',ticket,category:input.value.trim(),context_enabled:$('ioContext').checked});
  $('editIO').onclick=()=>{form.hidden=false;$('editIO').hidden=true;$('ioAddress').focus()};
  $('cancelIO').onclick=overview;
  $('removeIO').onclick=()=>{if(confirm(t.confirm))send({action:'remove',config:saved})};
  const help=$('categoryInfo');
  let pinned=false;
  function toggleHelp(open){$('categoryHelp').hidden=!open;help.setAttribute('aria-expanded',String(open))}
  help.onclick=()=>{pinned=!pinned;toggleHelp(pinned)};
  help.onpointerenter=e=>{if(e.pointerType==='mouse')toggleHelp(true)};
  help.onpointerleave=()=>{if(!pinned)toggleHelp(false)};
  help.onkeydown=e=>{if(e.key==='Escape'){pinned=false;toggleHelp(false)}};
  directory.set('io',{panel:'brokerPanel',singleton:true,title:()=>'ioBroker',
    items:()=>{
      if(!saved.address)return [];
      const record=systemItems.find(x=>x.key==='io');
      return [{id:'io',name:'ioBroker',summary:(saved.transport==='simple'?'Simple-API':'WebSocket')+' · '+saved.category,detail:saved.address,
        check:record&&{state:record.state,message:record.steps.join(' · '),at:record.at}}];
    },
    edit:()=>{show(saved);form.hidden=false;$('editIO').hidden=true;$('ioAddress').focus()},
    check:async()=>{
      const data=await (await request('check',{key:'io'})).json();
      drawSettings(data);const x=data.items.find(x=>x.key==='io');
      return {state:x.state,message:x.steps.join(' · ')};
    },
    confirm:()=>t.confirm,remove:()=>send({action:'remove',config:saved})
  });
  $('admin').addEventListener('languagechange',()=>{show(saved);overview()});
  send({action:'view'});
}
async function start() {
  lock(true);
  try{
    const settings=await (await request('settings')).json();
    drawSettings(settings,true);
    if(!settings.personal||settings.personal.admin)drawSettings(await (await request('check',{key:'db'})).json());
    setInterval(()=>{
      if($('admin').hidden && !document.hidden)
        request('settings').then(r=>r.json()).then(data=>{if($('admin').hidden)drawSettings(data)}).catch(()=>{
          $('connections').textContent='Status derzeit nicht erreichbar';
        });
    },60000);
  }catch(e){$('settingsResult').textContent='Einstellungen nicht erreichbar.'}
  info = await (await request('info')).json();
  accountsPanel().catch(()=>{});
  for(const a of document.querySelectorAll('[data-doc]')){
    if(info.help)a.href=info.help+a.dataset.doc;
    else a.hidden=true;
  }
  $('openMemory').hidden=info.memory===false;
  $('adminOpen').hidden=false;
  if(info.member)$('edit').hidden=true;
  $('managePoints').hidden=info.devices===false;
  $('openSpeech').hidden=info.speech===false;
  $('model').parentElement.hidden=$('limit').parentElement.hidden=!!info.member||!info.models.length;
  $('localLabel').hidden=!!info.models.length;
  if(!info.member)databasePanel();
  if(info.brokerAvailable)brokerPanel();
  if(info.sourceManager)sourcePanel();
  $('version').textContent = info.version;
  const check=$('releaseCheck'),file=$('releaseFile'),status=$('releaseStatus');
  const online=$('releaseOnline');
  online.hidden=check.hidden=!!info.member;
  online.onclick=async()=>{
    online.disabled=check.disabled=true;
    status.hidden=false;status.textContent=ui.checkingRelease;
    try{
      const response=await fetch('/api/release',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
      if(!response.ok)throw Error();
      const result=await response.json();
      if(result.problem){status.textContent=result.problem==='noRelease'?ui.noRelease:ui.releaseUnavailable;return}
      compareRelease(result.tag.slice(1));
    }catch{status.textContent=ui.releaseUnavailable}
    finally{online.disabled=check.disabled=false}
  };
  function compareRelease(version){
      const data={version,tag:'v'+version};
      const parts=v=>{
        const m=/^(\d{1,6})\.(\d{1,6})\.(\d{1,6})(?:-beta([1-9]\d{0,5}))?$/.exec(v);
        return [+m[1],+m[2],+m[3],m[4]?+m[4]:Infinity];
      };
      const a=parts(data.version),b=parts(info.version),i=a.findIndex((v,j)=>v!==b[j]);
      status.textContent=(i<0?ui.sameRelease:a[i]>b[i]?ui.newerRelease:ui.olderRelease)+' · '+data.version;
      if(i>=0&&a[i]>b[i]){
        const aLink=document.createElement('a');
        aLink.href='https://github.com/DasBo1975/James-Cortex/releases/tag/'+data.tag;
        aLink.rel='noreferrer';aLink.target='_blank';aLink.textContent=ui.releaseNotes;
        status.append(' ',aLink);
      }
  }
  check.onclick=()=>file.click();
  file.onchange=async()=>{
    const f=file.files[0];file.value='';
    if(!f)return;
    status.hidden=false;status.textContent=ui.badRelease;
    try{
      if(f.size>8192)return;
      const data=JSON.parse(await f.text());
      if(data.product!=='James Cortex'||typeof data.version!=='string'||data.tag!=='v'+data.version||!/^[a-f0-9]{64}$/.test(data.sha256))return;
      compareRelease(data.version);
    }catch{status.textContent=ui.badRelease}
  };
  if(info.modelManager)modelPanel();
  window.voicePanel?.('chat');
  lock(false);
  await openChat(null);
}
start().catch(() => statusText('James Cortex ist nicht erreichbar. Bitte Verbindung prüfen.'));

// Single-operator editor. Keep the revision and the entire device draft together.
{
  const dialog=$('devices'), body=$('roomBody');
  let data, groups, inbox, filter=null, busy=false, dirty=false;
  const node=(type,cls,...children)=>{
    const el=document.createElement(type);
    el.className=cls;
    el.append(...children);
    return el;
  };
  const div=(cls,...children)=>node('div',cls,...children);
  const title=text=>node('h3','',text);
  const note=text=>node('p','',text);
  const button=(label,fn,cls='')=>{
    const b=node('button',cls,label);
    b.type='button';
    b.onclick=fn;
    return b;
  };
  const field=(label,value)=>{
    const input=node('input','');
    input.type='text';
    input.value=value;
    input.setAttribute('aria-label',label);
    return {input,el:node('label','',label,input)};
  };
  const check=(caption,enabled,cls='choice')=>{
    const input=node('input','');
    input.type='checkbox';
    input.checked=enabled;
    return {input,el:node('label',cls,input,caption)};
  };
  function message(text='',warning=false) {
    $('pointStatus').textContent=text;
    $('pointStatus').className=warning?'warn':'';
  }
  const leave=()=>!busy && (!dirty || confirm(ui.devDiscardUnsavedChanges0));
  function screen(label,home=false) {
    dirty=false;
    message();
    $('deviceTitle').textContent=label;
    $('roomBack').hidden=home;
    $('syncPoints').disabled=!data?.connected;
    $('roomManage').hidden=$('syncPoints').hidden=!!data?.readonly||!home;
    body.replaceChildren();
    dialog.scrollTop=0;
  }
  function showError(text) {
    message(text,true);
    dialog.scrollTop=0;
  }
  async function send(action,edit,keepEditor=false) {
    if (busy) return;
    busy=true;
    body.inert=true;
    dialog.querySelector('header').inert=true;
    message(action==='list'?ui.devLoadingDevices1:action==='sync'?ui.devRefreshingSelection2:ui.devCheckingChanges94);
    try {
      const result=await (await request('devices',{action,revision:data?.revision,edit})).json();
      if(result.problem)throw Error(brokerLabels[result.problem]);
      if (!Array.isArray(result.rooms) || !Array.isArray(result.points)) throw Error(ui.devReopenDevicesAndTry3);
      data=result;
      groups=new Map();
      inbox=[];
      for (const p of data.points) {
        if (!p.device) {inbox.push(p);continue;}
        if (!groups.has(p.device)) groups.set(p.device,[]);
        groups.get(p.device).push(p);
      }
      if (filter!==null && filter!=='' && !data.rooms.includes(filter)) filter=null;
      if (action==='room' && keepEditor) {
        if (!data.rooms.includes(edit.to)) throw Error(ui.devCouldNotVerifyThe4);
        return true;
      }
      if (action==='room') rooms();
      else {
        if (action==='device') filter=null;
        overview();
      }
      if (action!=='list') message(action==='sync'?ui.devSelectionRefreshedAndVerified5:ui.devSavedAndVerified6);
    } catch (e) {
      showError(e.message);
    } finally {
      busy=false;
      body.inert=false;
      dialog.querySelector('header').inert=false;
    }
  }
  function icon(points) {
    const roles=points.map(p=>p.role).join(' ');
    const path=/light|dimmer/.test(roles)
      ? 'M9 17h6m-5 4h4M9 14c0-2-4-3-4-7a7 7 0 0 1 14 0c0 4-4 5-4 7z'
      : /temperature/.test(roles)
      ? 'M9 14V5a3 3 0 1 1 6 0v9a5 5 0 1 1-6 0M12 9v8'
      : points.some(p=>p.writable)
      ? 'M12 2v10M6 5a9 9 0 1 0 12 0'
      : 'M3 5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM6 13h3l2-5 3 9 2-4h2';
    const ns='http://www.w3.org/2000/svg';
    const svg=document.createElementNS(ns,'svg'), line=document.createElementNS(ns,'path');
    svg.setAttribute('viewBox','0 0 24 24');
    svg.setAttribute('aria-hidden','true');
    for (const [k,v] of Object.entries({d:path,stroke:'currentColor',fill:'none','stroke-width':1.7,'stroke-linecap':'round','stroke-linejoin':'round'})) line.setAttribute(k,v);
    svg.append(line);
    return node('span','glyph',svg);
  }
  function overview() {
    screen(ui.devDevices7,true);
    const count=inbox.length;
    if(!data.readonly)body.append(div('strip spread banner',
      div('',node('strong','',ui.devInbox8+count),note(count?ui.devAssignOrGroupIoBroker9:ui.devAllImportedDataPoints10)),
      button(ui.devOpenInbox11,incoming,'primary')));
    body.append(div('strip spread',title(ui.devRoomsAndDevices12)));
    const tabs=div('strip tabs');
    const all=[...groups.values()];
    for (const name of [null,...data.rooms,...(all.some(g=>!g[0].room)?['']:[])]) {
      const b=button(name===null?ui.devAllRooms13:name||ui.devNoRoom14,()=>{filter=name;overview();});
      b.setAttribute('aria-pressed',String(filter===name));
      tabs.append(b);
    }
    body.append(tabs);
    const sections=filter===null?[...data.rooms,'']:[filter];
    const tiles=div('tiles');
    let shown=0;
    for (const room of sections) {
      const rows=all.filter(g=>g[0].room===room);
      if (!rows.length) continue;
      shown+=rows.length;
      for (const g of rows.sort((a,b)=>a[0].name.localeCompare(b[0].name,'de'))) {
        const p=g[0], writes=g.filter(i=>i.write||i.dim).length;
        const tile=data.readonly?node('article','tile'):button('',()=>editor(p.device,[]),'tile');
        tile.append(icon(g),node('span','',node('strong','',p.name),
          node('small','',room||ui.devNoRoom14)),
          node('span','',data.readonly?'':'›'),node('span','sub',g.map(i=>i.function).join(' · ')),
          node('span','sub flag'+(writes?' enabled':''),writes?ui.devWritingEnabled16+writes:ui.devReadOnly17));
        if(!data.readonly)tile.title=ui.devSettingsFor18+p.name;
        tiles.append(tile);
      }
    }
    if (shown) body.append(title((filter===null?ui.devAllDevices19:filter||ui.devNoRoom14)+' · '+shown),tiles);
    if (!shown) body.append(div('box',title(ui.devNoDevicesYet20),note(data.readonly?'':ui.devOpenTheInboxTo95)));
    const when=data.synced?new Date(data.synced.replace(' ','T').replace(/([+-]\d\d)$/,'$1:00')).toLocaleString(general.language):ui.devPending21;
    if(!data.readonly)body.append(note(data.points.length+ui.devDataPoints22+data.points.filter(p=>p.write||p.dim).length+ui.devWritePermissionsLastSync23+when));
  }
  function changeRoom(from,to,keepEditor=false) {
    if (!to || to===from) return showError(ui.devEnterANewRoom24);
    if (data.rooms.some(r=>r!==from && r.toLocaleLowerCase('de')===to.toLocaleLowerCase('de')))
      return showError(ui.devThisRoomAlreadyExists25);
    return send('room',{from,to},keepEditor);
  }
  function rooms() {
    screen(ui.devRooms26);
    const add=field(ui.devNewRoom27,'');
    const create=button(ui.devCreate28,()=>changeRoom('',add.input.value.trim()),'primary');
    add.input.placeholder=ui.devEgLivingRoom29;
    body.append(div('box',add.el,create),note(ui.devRenamingKeepsDevicesIn30));
    for (const name of data.rooms) {
      const count=[...groups.values()].filter(g=>g[0].room===name).length;
      const item=field(ui.devRoomName31,name);
      const remove=button(ui.devDeleteRoom32,()=>{
        const impact=count===0?ui.devTheRoomIsEmpty33:count===1?ui.devTheDeviceWillMove34:
          ui.devAll35+count+ui.devDevicesWillMoveTo36;
        if (confirm(ui.devDeleteRoom37+name+ui.dev38+impact+ui.devDevicesAndTheirPermissions39))
          send('room',{from:name,to:'',detach:true});
      },'remove');
      body.append(div('box roomRow',item.el,button(ui.devRename40,()=>changeRoom(name,item.input.value.trim())),remove,
        note(count===1?ui.devDevice96:count+ui.devDevices41)));
    }
  }
  function incoming() {
    screen(ui.devInbox42);
    body.append(note(ui.devChoosePropertiesToGroup43));
    if (!inbox.length) {
      body.append(title(ui.devNoPendingAssignments44),note(ui.devAddIndividualDataPoints45));
      return;
    }
    const list=div('pointList'), selected=new Set();
    const to=node('select','');
    to.setAttribute('aria-label',ui.devTargetDevice46);
    to.add(new Option(ui.devNewDevice47,''));
    for (const [key,[p]] of groups) to.add(new Option(p.name+' · '+(p.room||ui.devNoRoom14),key));
    const next=button(ui.devContinue48,()=>editor(to.value||null,inbox.filter(p=>selected.has(p.key))),'primary');
    next.disabled=true;
    for (const p of inbox) {
      const choice=check(div('',node('strong','',p.name+' · '+p.function),
        note([p.label,p.role,p.unit].filter(Boolean).join(' · ')),node('small','',p.id)),false,'pick');
      choice.input.onchange=()=>{
        if(choice.input.checked) selected.add(p.key); else selected.delete(p.key);
        next.textContent=selected.size?ui.devContinueWith49+selected.size:ui.devContinue48;
        next.disabled=!selected.size;
      };
      list.append(choice.el);
    }
    body.append(list,div('strip actions',to,next));
  }
  function editor(device,extra) {
    screen(device?ui.devDeviceSettings50:ui.devNewDevice47);
    const prev=groups.get(device)||[], points=prev.concat(extra);
    const first=points[0];
    const name=field(ui.devDeviceName51,first.name), aliases=field(ui.devAlternativeDeviceNames52,first.aliases.join(', '));
    const article=node('select','');
    for (const a of ['','der','die','das']) article.add(new Option(a||ui.devNoArticle53,a));
    article.value=first.article||'';
    name.input.placeholder=ui.devEgCeilingLight54;
    aliases.input.placeholder=ui.devEgLampOverheadLight55;
    const room=node('select','');
    room.add(new Option(ui.devNoRoom14,''));
    for (const r of data.rooms) room.add(new Option(r,r));
    room.value=first.room || filter || '';
    const dest=node('label','',ui.devAssignedRoom56,room);
    const saveButton=button(ui.devSave57,()=>save(),'primary');
    const newRoom=field(ui.devRoomName31,'');
    newRoom.input.id='inlineRoomName';
    newRoom.input.placeholder=ui.devEgOffice58;
    const open=button(ui.devNewRoom27,()=>{
      creation.hidden=false;
      open.hidden=true;
      room.disabled=saveButton.disabled=true;
      newRoom.input.focus();
    });
    function closeRoomForm() {
      creation.hidden=true;
      open.hidden=false;
      room.disabled=saveButton.disabled=false;
      newRoom.input.value='';
      message();
      room.focus();
    }
    async function createRoom() {
      const value=newRoom.input.value.trim();
      if (!await changeRoom('',value,true)) return;
      // Only replace the selection. Keep the unsaved device and all member rows mounted.
      room.add(new Option(value,value));
      room.value=value;
      dirty=true;
      closeRoomForm();
      message(ui.devRoomCreatedAndSelected59);
    }
    const creation=div('strip',newRoom.el,button(ui.devCreate28,createRoom,'primary'),
      button(ui.devCancel60,closeRoomForm));
    creation.hidden=true;
    newRoom.input.onkeydown=e=>{
      if (e.isComposing || !['Enter','Escape'].includes(e.key)) return;
      e.preventDefault();
      if (e.key==='Enter') createRoom(); else closeRoomForm();
    };
    body.append(
      div('box',title(ui.devDevice61),div('pair',name.el,node('label','',ui.devGermanArticleOptional62,article)),
        note(ui.devForGermanChooseThe63),
        aliases.el,
        note(ui.devTheseNamesReferTo64)),
      div('box',title(ui.devRoom65),div('strip roomChoice',dest,open),creation,
        note(ui.devChooseALocationEg66)),
      title(ui.devProperties67),note(ui.devLabelEachDataPoint68));
    const rows=[];
    for (const p of points) {
      const fieldName=field(ui.devLabel69,p.function);
      fieldName.input.placeholder=ui.devEgBrightness70;
      const read=check(ui.devDirectAnswers71,p.read);
      const write=check(ui.devSwitchOnAndOff72,p.write);
      const dim=check(ui.devAllowDimming73,!!p.dim);
      const report=check(ui.reportMode,!!p.report);
      const source=field(ui.reportSource,p.report?.source||'');
      const age=field(ui.reportAge,p.report?.maxAge??'');
      age.input.type='number';age.input.min='1';age.input.step='1';
      const details=div('box',note(ui.reportHelp),source.el,age.el);
      const access=div('strip',read.el,p.writable?write.el:p.dimmer?dim.el:node('span','flag',ui.devReadOnly74));
      read.input.onchange=()=>{
        report.input.disabled=p.type!=='boolean'||!read.input.checked;
        if(report.input.disabled)report.input.checked=false;
        details.hidden=!report.input.checked;
        write.input.disabled=!p.writable || !read.input.checked || report.input.checked;
        if (write.input.disabled) write.input.checked=false;
        dim.input.disabled=!p.dimmer || !read.input.checked || report.input.checked;
        if (dim.input.disabled) dim.input.checked=false;
      };
      report.input.onchange=read.input.onchange;
      read.input.onchange();
      const result=note('');
      result.setAttribute('role','status');
      const measure=button(ui.devReadValue75,async()=>{
        measure.disabled=true;
        result.textContent=ui.devReading76;
        try {
          const value=await (await request('devices',{action:'measure',revision:data.revision,key:p.key})).json();
          result.textContent=[value.unverified?ui.reportInvalid:value.text||brokerLabels[value.problem]||brokerLabels.failed,
            value.source,value.quality!=null?'Q '+value.quality:null,value.ack!=null?'ACK '+value.ack:null,
            value.unverified&&value.stamp?new Date(value.stamp).toLocaleString():null].filter(Boolean).join(' · ');
        } catch(e) {result.textContent=e.message;}
        finally {measure.disabled=false;}
      });
      const range=p.min!=null && p.max!=null?ui.devRange77+p.min+'–'+p.max+(p.unit?' '+p.unit:''):p.unit;
      const content=div('box',node('strong','',p.label||p.function),node('span','path',p.id),
        note([p.role,p.type,range].filter(Boolean).join(' · ')),fieldName.el,
        div('strip',p.read?measure:note(ui.devDirectAnswersDisabled78),result),
        node('b','',ui.devPermissions79),access);
      if (p.dimmer) content.append(node('span','path',ui.devDimmingTarget80+p.dimmer.target),
        note(ui.devDimmingMayTurnThe81));
      if (p.writable) content.append(node('span','path',ui.devSwitchTarget82+p.target));
      if(p.type==='boolean')content.append(report.el,details);
      const row={p,fieldName,read,write,dim,report,source,age,removed:false};
      const detach=button(ui.devMoveToInbox83,()=>{
        row.removed=!row.removed;
        for (const el of [fieldName.input,read.input,write.input,dim.input,report.input,source.input,age.input]) el.disabled=row.removed;
        if (!row.removed) read.input.onchange();
        detach.textContent=row.removed?ui.devKeep84:ui.devMoveToInbox83;
        warning.hidden=!row.removed;
        dirty=true;
      },'remove');
      const warning=note(ui.devSavingDetachesThisProperty85);
      warning.hidden=true;
      content.append(div('strip',detach,warning));
      body.append(content);
      rows.push(row);
    }
    const save=()=>{
      const active=rows.filter(r=>!r.removed);
      if(active.some(r=>r.report.input.checked&&(!/^system\.adapter\.[\w-]+\.\d+$/.test(r.source.input.value.trim())||
        r.age.input.validity.badInput||!r.age.input.checkValidity()||r.age.input.value&&!Number.isSafeInteger(Number(r.age.input.value)))))return showError(ui.reportConfig);
      const edit={device,name:name.input.value.trim(),article:article.value,room:room.value,
        aliases:aliases.input.value.split(',').map(v=>v.trim()).filter(Boolean),
        members:active.map(r=>({key:r.p.key,function:r.fieldName.input.value.trim(),
          report:r.report.input.checked?{source:r.source.input.value.trim(),maxAge:r.age.input.value?Number(r.age.input.value):null}:null,
          read:r.read.input.checked,write:r.write.input.checked,dim:r.dim.input.checked,binding:r.p.dimmer?.binding}))};
      if (!edit.name || edit.members.some(m=>!m.function)) return showError(ui.devEnterADeviceName86);
      if (!active.length && !device) return showError(ui.devChooseAtLeastOne87);
      if (!active.length && !confirm(ui.devDisbandThisDeviceAnd88)) return;
      const targets=active.filter(r=>r.write.input.checked||r.dim.input.checked)
        .map(r=>r.dim.input.checked?ui.devDim89+r.p.dimmer.target:ui.devSwitch90+r.p.target);
      if (targets.length && !confirm(ui.devAllowWritesFor91+edit.name+ui.devCheckTheTargets92+targets.join('\n'))) return;
      send('device',edit);
    };
    body.append(div('strip actions spread',note(ui.saveHint),saveButton));
  }
  $('managePoints').onclick=()=>{
    toggle(false);
    $('syncPoints').title=ui.devRefreshFromIoBrokerRemoved93;
    $('closePoints').setAttribute('aria-label',ui.closeDevices);
    filter=null;
    data=null;
    screen(ui.devDevices7,true);
    dialog.showModal();
    send('list');
  };
  $('roomBack').onclick=()=>{if (leave()) overview();};
  $('roomManage').onclick=()=>{if (data) rooms(); else send('list');};
  $('syncPoints').onclick=()=>{if (data) send('sync'); else send('list');};

  $('closePoints').onclick=()=>{if (leave()) dialog.close();};
  body.oninput=e=>{if (e.target.id!=='inlineRoomName' && !e.target.closest('.pick') && !e.target.closest('.actions')) dirty=true;};
  dialog.oncancel=e=>{if (!leave()) e.preventDefault();};
}

// Only the authenticated, read-only projection of stored turns is used here.
function showVoice(open) {
  if (open && !leaveLibrary()) return;
  if (open) closeAdmin();
  toggle(false);
  $('voiceView').hidden=!open;
  $('voiceView').parentElement.classList.toggle('showVoice',open);
  if (open) {
    $('diagnostics').setAttribute('aria-current','page');
    $('voiceTitle').focus();
  } else {
    $('diagnostics').removeAttribute('aria-current');
    $('question').focus({preventScroll:true});
  }
}
{
  const filter=$('voiceFilter'), list=$('voiceList'), status=$('voiceStatus');
  const stamp={format:v=>new Intl.DateTimeFormat(general.language,{timeZone:general.zone,dateStyle:'medium',timeStyle:'medium'}).format(v)};
  const ms=n=>Number.isFinite(n)?n.toLocaleString(general.language)+' ms':'–';
  const value=v=>v===true?ui.vdOn:v===false?ui.vdOff:v??'–';
  let entries=[], timingTimer;
  function confirmation(row) {
    const r=row.receipt;
    if (r.kind) {
      if (row.switchProof==='already') return [ui.vdAlready,'ok'];
      if (row.switchProof==='verified') return [ui.vdVerified,'ok'];
      return [r.attempted?ui.vdNoProof:ui.vdNoSwitch,'warn'];
    }
    if (row.state!=='done') return [ui.vdIncomplete,'warn'];
    if (row.guard==='unresolved_switch') return [ui.vdTargetUnclear,'warn'];
    if (row.guard==='unverified_switch') return [ui.vdGuard,'warn'];
    if (row.outcome==='denied') return [ui.vdNoAction,'warn'];
    if (row.reads.some(a=>a.state!=='confirmed')) return [ui.vdPartial,'warn'];
    if (row.reads.length) {
      const lookup=row.reads.every(a=>(a.tool||a.kind).endsWith('house_references'));
      return [lookup?ui.vdLookup:ui.vdReadOnly,''];
    }
    return [ui.vdNoAction,''];
  }
  function card(row) {
    const el=element('article','','vCard'), meta=element('div','','vMeta');
    el.dataset.turn=row.id;
    const [label,tone]=confirmation(row), r=row.receipt, times=row.times;
    const when=row.started??row.received;
    const clock=Number.isFinite(when)?stamp.format(when)+(row.started==null?ui.vdReceived:''):ui.vdNoTime;
    meta.append(element('time',clock),element('b',row.name||ui.vdUnknownSite),
      element('span',row.room||ui.vdNoRoom),element('span',label,'vBadge '+tone));
    const tags=element('div','','vTags');
    const task=r.kind||row.intent;
    const action=({dim:ui.vdDim,switch:ui.vdSwitch,read:ui.vdRead,unclear:ui.vdUnclear})[task]||
      (row.outcome==='denied'?ui.vdUnknownTarget:row.reason||'–');
    const requested=r.requested??row.value;
    const desired=task==='dim' && Number.isFinite(requested)?requested+' %':value(requested);
    const device=row.device?(row.location?row.device+' · '+row.location:row.device):'–';
    tags.append(element('b',ui.vdRoute+(row.route||'–')),element('span',ui.vdAction+action),
      element('span',ui.vdDevice+device),element('span',ui.vdTarget+desired));
    const engine=({supertonic:'Supertonic 3',piper:'Piper'})[row.speech?.engine]||row.speech?.engine||ui.vdTts;
    if (row.speech) tags.append(element('span',engine+' · '+row.speech.voice+(row.speech.fallback?ui.vdFallback:'')));
    const panel=element('dl','','vTimes');
    const marks=row.speech?.markers||{};
    for (const [k,v] of [['Whisper',times.stt],['James Cortex',times.core],[engine,times.tts],
         [ui.vdFirst,marks.notice_fetch??marks.answer_fetch],[ui.vdFetch,marks.answer_fetch],
         [ui.vdTotal,times.ready]]) {
      const field=element('div','');
      field.append(element('dt',k),element('dd',ms(v)));
      panel.append(field);
    }
    const proof=element('details','');
    proof.append(element('summary',ui.vdDetails));
    const line=s=>proof.append(element('div',s));
    if (r.kind) {
      line(ui.vdSent+(r.submitted?ui.vdYes:r.attempted?ui.vdUnknown:ui.vdNo)+' · '+ms(r.ms));
      for (const [name,read] of [[ui.vdBefore,r.before],[ui.vdAfter,r.after]]) {
        if (read) line(name+' · '+value(read.value)+ui.vdRaw+(read.ack?ui.vdAck:ui.vdNoAck));
      }
      if (r.raw_expected!=null) line(ui.vdExpected+r.raw_expected);
    } else line(ui.vdNoCommand);
    for (const a of row.reads) line((a.tool||a.kind||ui.vdReadAccess)+' · '+(ui['vd'+a.state]||a.state));
    if (row.explicit?.length) line(ui.vdRoom+row.explicit.join(', '));
    line(ui.vdRounds+(row.rounds??'–'));
    line(ui.vdNotice+ms(marks.notice_fetch)+ui.vdEnd+ms(marks.notice_end));
    line(ui.vdTiming);
    line(ui.vdTransport+ms(times.transport)+ui.vdIncluded);
    line(ui.vdId+row.id);
    el.append(meta,element('small',ui.vdTranscript),element('h2',row.question||'–'),
      tags,element('small',ui.vdAnswer),element('p',row.answer||ui.vdNoAnswer),panel,proof);
    return el;
  }
  function render() {
    const rows=entries.filter(r=>!filter.value||r.source===filter.value);
    status.textContent=rows.length===0?ui.vdEmpty:
      rows.length+(rows.length===1?ui.vdOne:ui.vdMany)+ui.vdOrder;
    list.replaceChildren(...rows.map(card));
    $('voiceScroll').scrollTop=0;
  }
  // CT408 reports all bridge timings together, after sending the audio URL.
  // Refresh only the already displayed turn, once. Never submit the command again.
  async function finishTiming(row) {
    if ($('voiceView').hidden || entries[0]!==row) return;
    try {
      const result=await (await request('voice-diagnostics')).json();
      const updated=result.items.find(r=>r.id===row.id);
      if (entries[0]!==row || updated?.times.ready==null) return;
      entries[0]=updated;
      const old=[...list.children].find(el=>el.dataset.turn===row.id);
      if (old) {
        const fresh=card(updated);
        fresh.querySelector('details').open=old.querySelector('details').open;
        old.replaceWith(fresh);
      }
    } catch { /* Leave the recorded values and manual refresh available. */ }
  }
  async function load() {
    if ($('voiceRefresh').disabled) return;
    clearTimeout(timingTimer);
    $('voiceRefresh').disabled=filter.disabled=true;
    status.textContent=ui.vdLoading;
    try {
      const result=await (await request('voice-diagnostics')).json();
      entries=result.items;
      const latest=entries[0];
      if (latest?.received!=null && latest.times.ready==null && ['done','limited'].includes(latest.state)) {
        timingTimer=setTimeout(()=>finishTiming(latest),2000);
      }
      const selected=filter.value, sources=new Map();
      for (const item of entries) if (item.source && !sources.has(item.source)) sources.set(item.source,item.name);
      filter.replaceChildren(new Option(ui.vdAll,''));
      for (const [id,name] of sources) {
        const duplicate=[...sources.values()].filter(n=>n===name).length>1;
        filter.add(new Option((name||ui.vdUnknownName)+(duplicate?' · '+id.slice(-6):''),id));
      }
      if (sources.has(selected)) filter.value=selected;
      render();
    } catch (e) {
      list.replaceChildren();
      status.textContent=ui.vdError+e.message;
    } finally { $('voiceRefresh').disabled=filter.disabled=false; }
  }
  filter.onchange=render;
  $('diagnostics').onclick=()=>{showVoice(true);if (!$('voiceView').hidden) load();};
  $('voiceRefresh').onclick=load;
  $('voiceBack').onclick=()=>showVoice(false);
}

{
  const dialog=$('speech'), engine=$('engine'), lang=$('language'), speaker=$('speaker');
  const player=$('listen'), note=$('speechNote'), state=$('speechState');
  const names=new Intl.DisplayNames(['de'],{type:'language'});
  const labels={speed:'Sprechtempo',steps:'Syntheseschritte',silence_duration:'Abschnittspause',sentence_silence:'Satzpause'};
  let servers={}, saved=null, url, busy=false, drafts={};
  const title=id=>id==='piper'?'Piper':'Supertonic 3';
  const display=id=>id.replace(/^de_DE-/,'').split('-').map(x=>x[0].toUpperCase()+x.slice(1)).join(' ');
  function activeLabel() {
    $('speechActive').textContent='Aktiv · '+(saved?
      [title(saved.engine),display(saved.voice),names.of(saved.lang),saved.speed+'×'].join(' · '):
      'Piper · Jarvis Medium · Deutsch · Standard');
  }
  function stop() {
    player.pause();
    player.removeAttribute('src');
    if (url) URL.revokeObjectURL(url);
    url=null;
    player.load();
  }
  function locks() {
    const offline=!servers[engine.value];
    for (const id of ['m5De','m5Na']) $(id).disabled=busy||!servers.supertonic;
    for (const id of ['engine','speechRefresh','speechReset','speechText']) $(id).disabled=busy;
    for (const id of ['language','speaker','preview','speechSave']) $(id).disabled=busy||offline;
    for (const input of $('speechParams').querySelectorAll('input')) input.disabled=busy;
  }
  function voices(preferred) {
    const spec=servers[engine.value];
    speaker.replaceChildren();
    for (const [id,code] of Object.entries(spec.voices)) {
      if (!code||code===lang.value) speaker.add(new Option(display(id),id));
    }
    for (const id of [preferred,spec.default]) {
      if ([...speaker.options].some(o=>o.value===id)) {speaker.value=id;break;}
    }
  }
  function show() {
    stop();
    const id=engine.value, spec=servers[id], values=drafts[id]||{};
    state.textContent=title(id)+(spec?' · Bereit'+(spec.version?' · Version '+spec.version:''):' · Nicht erreichbar');
    state.classList.toggle('offline',!spec);
    lang.replaceChildren();
    speaker.replaceChildren();
    $('speechParams').replaceChildren();
    if (spec) {
      for (const code of [...spec.languages].sort((a,b)=>names.of(a).localeCompare(names.of(b),'de')))
        lang.add(new Option(names.of(code),code));
      lang.value=spec.languages.includes(values.lang)?values.lang:spec.languages.includes('de')?'de':spec.languages[0];
      voices(values.voice);
      for (const [k,[min,max,step,def]] of Object.entries(spec.params)) {
        const label=element('label',labels[k]||k), input=document.createElement('input'), out=element('output','');
        Object.assign(input,{type:'range',min,max,step,value:values[k]??def,name:k});
        input.oninput=()=>{out.value=input.value.replace('.',',')+(k==='speed'?'×':k==='steps'?'':' s');};
        input.oninput();
        label.append(input,out);
        $('speechParams').append(label);
      }
    }
    locks();
  }
  function draft() {
    const p={engine:engine.value,lang:lang.value,voice:speaker.value};
    for (const input of $('speechParams').querySelectorAll('input')) p[input.name]=input.valueAsNumber;
    drafts[p.engine]=p;
    return p;
  }
  async function run(action) {
    if (busy) return;
    if (action==='reset'&&!confirm('Für alle Sprachsatelliten Piper mit Jarvis Medium und Standardtempo wiederherstellen?')) return;
    stop();
    busy=true;
    locks();
    const sample=action==='na'||action==='de';
    note.textContent=action==='preview'||sample?'Hörprobe wird erzeugt …':action==='load'?'Verbindungen werden geprüft …':'Speichern …';
    try {
      if (action==='load') {
        const data=await (await request('speech')).json();
        servers=data.servers;
        saved=data.active;
        drafts=saved?{[saved.engine]:saved}:{};
        engine.value=saved?.engine||'piper';
      } else if (action==='refresh') {
        const data=await (await request('speech')).json();
        servers=data.servers;
        saved=data.active;
      } else if (action==='preview'||sample) {
        const text=$('speechText').value.trim();
        if (!sample&&!text) throw new Error('Bitte gib einen Text für die Hörprobe ein.');
        const probe={action:'compare_m5',lang:action};
        if(sample&&$('m5Context').value!=='list')probe.sample=$('m5Context').value;
        const blob=await (await request('speech',sample?probe:{action,profile:draft(),text})).blob();
        if (!dialog.open) return;
        player.src=url=URL.createObjectURL(blob);
        note.textContent='Hörprobe bereit · '+(sample?'M5 · '+(action==='de'?'Deutsch':'Sprachneutral'):display(speaker.value));
        await player.play().catch(()=>{note.textContent='Zum Anhören auf Wiedergabe drücken.';});
        return;
      } else {
        const result=await (await request('speech',{action,profile:action==='reset'?null:draft()})).json();
        saved=result.active;
        if (!saved) {engine.value='piper';drafts={};}
      }
      activeLabel();
      show();
      note.textContent=action==='save'?'Gespeichert.':action==='reset'?'Standard wiederhergestellt.':'';
    } catch (e) {
      note.textContent=e.message;
      if (action==='load') {servers={};show();}
    } finally {busy=false;locks();}
  }
  $('openSpeech').onclick=()=>{toggle(false);dialog.showModal();run('load');};
  $('speechClose').onclick=()=>dialog.close();
  dialog.onclose=stop;
  engine.onchange=()=>{note.textContent='';show();};
  lang.onchange=()=>{voices(speaker.value);draft();};
  dialog.oninput=e=>{
    if (e.target!==engine&&e.target!==lang&&servers[engine.value]) draft();
    if (e.target!==player) {stop();note.textContent='';}
  };
  $('preview').onclick=()=>run('preview');
  $('m5De').onclick=()=>run('de');
  $('m5Na').onclick=()=>run('na');
  $('speechRefresh').onclick=()=>run('refresh');
  $('speechSave').onclick=()=>run('save');
  $('speechReset').onclick=()=>run('reset');
}

{
  const library=$('library'), rows=$('memRows'), editor=$('memEditor'), notice=$('memNotice');
  const scroll=$('memScroll'), owner=()=>({shared:ui.memText0,unknown:ui.memText1});
  const intro=()=>({
    house:ui.memHouseInfo,
    active:ui.memText2,
    proposal:ui.memText3,
    solution:ui.memText4,
    legacy:ui.memText5
  });
  const date={format:v=>new Intl.DateTimeFormat(general.language,{dateStyle:'medium',timeStyle:'short',timeZone:general.zone}).format(v)};
  const stamp=v=>v && Number.isFinite(Date.parse(v))?date.format(new Date(v)):ui.memText6;
  let area='active', page=1, seq=0, timer, editing=null, busy=false, original='', y=0;
  const draft=()=>JSON.stringify(['memKind','memCategory','memText','memSubjects','memPrivacy'].map(id=>$(id).value));
  const namesOf=m=>m.subjects_json ? JSON.parse(m.subjects_json) : m.kind==='personal'&&m.owner===info.operator?[info.owner]:[];
  const selectedNames=()=>$('memSubjects').value.split(',').map(n=>n.trim().replace(/\s+/g,' ')).filter(Boolean);
  let people=[];
  function shortcuts(names) {
    $('memNames').replaceChildren(...Array.from(new Set(names),name=>button('+ '+name,()=>{
      const current=selectedNames();
      if(!current.some(n=>n.toLowerCase()===name.toLowerCase())) current.push(name);
      $('memSubjects').value=current.join(', ');
    })));
  }
  let ruleState=null;
  const changes=()=>area==='rules' && ruleState && ($('memAuthor').value.trim()!==(ruleState.author||'') || Object.keys(ruleState.rules).some(k=>$('choice-'+k).value!==ruleState.rules[k]));
  const mayLeave=()=>!busy && (!(changes()||(!editor.hidden && original!==draft())) || confirm(ui.memText9));
  const api=async payload=>(await request('memory',payload)).json();
  function button(text,run,cls='') {
    const b=element('button',text,cls);
    b.onclick=run;
    return b;
  }
  function scope() {
    const kind=$('memKind').value;
    $('memRelations').hidden=kind!=='personal';
    if(kind==='house')$('memPrivacy').value='normal';
    $('memPrivacy').disabled=kind==='house';
    $('memScope').textContent=$('memPrivacy').value==='private'?ui.memText10
      :$('memKind').value==='personal'
      ?ui.memText11
      :ui.memText12;
  }
  function setEditor(open) {
    for(const id of ['memOverview','memRows','addMemory','refreshMemory']) $(id).hidden=open;
    $('memPages').hidden=open || !rows.querySelector('details');
    editor.hidden=!open;
    notice.textContent='';
    if(!open) {
      editing=null;
      $('memText').value=$('memCategory').value='';
      scroll.scrollTop=y;
    }
  }
  function begin(item=null) {
    if(busy) return;
    clearTimeout(timer);
    ++seq;
    y=scroll.scrollTop;
    const copy=item?.metadata.kind==='legacy';
    editing=item;
    $('memHeading').textContent=copy?ui.memText13:item?ui.memText14:ui.memText15;
    $('memKind').value=copy?'personal':item?.metadata.kind || (!info.member&&['solution','house'].includes(area)?area:'personal');
    $('memText').value=item?.text||'';
    $('memCategory').value=copy?'':item?.metadata.topic||'';
    $('memSubjects').value=item?namesOf(item.metadata).join(', '):$('memKind').value==='personal'?info.owner:'';
    $('memPrivacy').value=item?.metadata.privacy||'normal';
    shortcuts(people);
    const ticket=seq;
    const suggest=button(ui.memText16,async()=>{
      suggest.disabled=true;
      try {
        const data=await (await request('devices',{action:'list'})).json();
        if(ticket!==seq||editor.hidden)return;
        const readable=data.points.filter(p=>p.device&&p.read&&p.name);
        const rooms=[...new Set(readable.map(p=>p.room))];
        if(!rooms.length){suggest.textContent=ui.memText18;return}
        const choose=element('select','');
        choose.setAttribute('aria-label',ui.memSourceRoom);
        choose.add(new Option(ui.memSourceRoom,''));
        rooms.forEach((room,i)=>choose.add(new Option(room||'–',String(i))));
        choose.onchange=()=>{
          if(!choose.value)return;
          shortcuts([...people,...readable.filter(p=>p.room===rooms[+choose.value]).map(p=>p.name)]);
          $('memNames').append(choose);
        };
        suggest.replaceWith(choose);
      } catch {
        suggest.textContent=ui.memText19;
      }
    });
    if(info.devices)$('memNames').append(suggest);
    original=draft();
    scope();
    setEditor(true);
    scroll.scrollTop=0;
    $('memText').focus();
  }
  async function change(payload,message,target) {
    if(busy) return;
    busy=true;
    for(const id of ['memEditor','memOverview','memRows','memPages']) $(id).inert=true;
    notice.textContent=ui.memText20;
    let ok=false;
    try {
      const result=await api({...payload,confirmed:true});
      if(!result.confirmed) throw Error(ui.memText21);
      ok=true;
    } catch(e) {
      notice.textContent=e.message+ui.memText22;
      scroll.scrollTop=0;
    } finally {
      busy=false;
      for(const id of ['memEditor','memOverview','memRows','memPages']) $(id).inert=false;
    }
    if(!ok) {
      $('memSave').disabled=true;
      $('memRows').inert=true;
      $('addMemory').disabled=true;
      return;
    }
    const position=editor.hidden?scroll.scrollTop:y;
    setEditor(false);
    if(target && (target!==area||payload.action==='add')) {
      area=target; resetFilters(); await load(message,true);
    } else await load(message,true,position);
  }
  function renderDetails(item,box) {
    const m=item.metadata, old=m.kind==='legacy';
    box.replaceChildren(element('p',item.text,'memText'));
    if(m.original)box.prepend(element('strong',ui.memMeaning));
    const meta=element('dl','');
    for(const [key,val] of [
      [ui.memText23,m.origin],[ui.memText24,stamp(m.created)],
      [ui.memLabel40,namesOf(m).join(', ')||ui.memText1],[ui.memText25,m.topic||ui.memText26],
      [ui.memText27,m.reported_by||(m.turn?info.owner:ui.memText28)],
      [ui.memText29,old?ui.memText30:m.privacy==='private'?ui.memText31:ui.memText32],
      [ui.memText33,old?ui.memText34:String(m.version||1)],
      [ui.memText35,m.reliability||ui.memText30],
      [ui.memText36,m.valid_from||m.valid_to?(m.valid_from||ui.memText37)+' – '+(m.valid_to||'offen'):ui.memText39]
    ])meta.append(element('dt',key),element('dd',val||ui.memText40));
    box.append(meta);
    if(item.original||m.original) {
      const source=element('details','','memTech');
      source.append(element('summary',ui.memText41),element('p',m.original||item.original));
      box.append(source);
    }
    const tech=element('details','','memTech');
    tech.append(element('summary',ui.memText42),element('p','ID '+item.id+(m.revision?' · Revision '+m.revision:'')+(m.source_id?ui.memText99+m.source_id:'')));
    if(m.previous_revision)tech.append(element('p',ui.memText45+m.previous_revision));
    box.append(tech);
    if(m.kind==='proposal'||(info.member && m.owner==='shared'))return;
    const actions=element('div','','memBar');
    actions.append(button(old?ui.memText13:ui.memText46,()=>begin(item)));
    if(!old)actions.append(button(ui.memText47,()=>{
      if(confirm(ui.memText48+item.text))
        change({action:'delete',id:item.id,revision:m.revision},ui.memText49);
    },'danger'));
    box.append(actions);
  }
  function selected(){
    const checks=Array.from(rows.querySelectorAll('input[type=checkbox]:enabled'));
    const n=checks.filter(i=>i.checked).length;
    $('memAll').checked=n>0&&n===checks.length;
    $('memAll').indeterminate=n>0&&n<checks.length;
    $('memReview').disabled=!n;
    $('memReview').textContent=ui.memText50+n+')';
  }
  function display(result) {
    rows.replaceChildren();
    rows.inert=false;
    page=result.page;
    const size=+$('memSize').value, start=(page-1)*size;
    $('memRange').textContent=result.total?(start+1)+'–'+(start+result.items.length)+ui.memText51+result.total:ui.memText52;
    $('memPage').textContent=page+' / '+result.pages;
    $('memPrev').disabled=page===1;
    $('memNext').disabled=page>=result.pages;
    $('memPages').hidden=!result.total;
    $('memBulk').hidden=area!=='proposal'||!result.total;
    const topic=$('memTopic'), chosen=topic.value;
    topic.replaceChildren(new Option(ui.memText54,''));
    $('memSuggestions').replaceChildren();
    for(const name of result.topics) {
      topic.add(new Option(name,name));
      $('memSuggestions').append(new Option(name,name));
    }
    if(chosen&&!result.topics.includes(chosen))topic.add(new Option(chosen,chosen));
    topic.value=chosen;
    const filter=$('memPerson'), selectedPerson=filter.value;
    people=result.people||[];
    filter.replaceChildren(new Option(ui.memText55,''),...people.map(n=>new Option(n,'person:'+n)),new Option(ui.memText98,'unknown'));
    if(selectedPerson&&!Array.from(filter.options).some(o=>o.value===selectedPerson))
      filter.add(new Option(selectedPerson.replace(/^person:/,''),selectedPerson));
    filter.value=selectedPerson;
    for(const t of $('memTabs').querySelectorAll('button span:not([data-ui])'))t.textContent=result.counts[t.parentElement.dataset.area];
    if(!result.items.length) {
      const empty=element('div','','memEmpty');
      const filtered=$('memQuery').value.trim()||chosen||$('memPerson').value;
      const title=filtered?ui.memText58:{
        house:ui.memHouseEmpty,active:ui.memText59,proposal:ui.memText60,
        solution:ui.memText61,legacy:ui.memText62}[area];
      empty.append(element('h2',title),element('p',filtered?ui.memText63:{
        house:ui.memHouseInfo,active:ui.memText64,
        proposal:ui.memText65,
        solution:ui.memText66,
        legacy:ui.memText67}[area]));
      if(!filtered&&area==='active'&&result.counts.legacy)
        empty.append(button(ui.memText68,()=>switchArea('legacy')));
      rows.append(empty);
    }
    let previous;
    for(const r of result.items) {
      const group=$('memGroup').value;
      const relation=(r.subjects?.length?r.group_name:r.owner==='shared'?ui.memText0:ui.memText98)||(r.owner===info.operator?info.owner:owner()[r.owner]);
      const name=group==='owner'?relation:r.topic;
      if(group&&name!==previous)rows.append(element('h3',name,'memGroupTitle'));
      previous=name;
      const line=element('div','','memLine'), entry=element('details','','memItem');
      const summary=element('summary',''), box=element('div','','memDetail');
      const title=element('span',r.title);
      if(r.privacy==='private'){
        const label=element('strong',ui.memText71,'memPrivate');
        label.title=ui.memText72;
        title.prepend(label);
      }
      summary.append(title,element('small',group==='owner'?r.topic:relation),
        element('time',r.modified?stamp(r.modified):ui.memText30));
      entry.append(summary,box);
      const old=area==='legacy';
      entry.ontoggle=async()=>{
        if(!entry.open||box.childElementCount)return;
        box.textContent=ui.memText73;
        try {
          const item=await api({action:'detail',legacy:old,id:r.id});
          if(entry.isConnected&&item.id===r.id)renderDetails(item,box);
        } catch(e){ box.textContent=e.message; }
      };
      if(area==='proposal') {
        const check=document.createElement('input');
        check.type='checkbox';check.setAttribute('aria-label',ui.memText74+r.title);
        check.disabled=r.individual===true;
        check.onchange=selected;
        line.append(check);
      }
      line.append(entry);rows.append(line);
    }
    selected();
  }
  function resetFilters(){
    $('memQuery').value=$('memPerson').value=$('memTopic').value='';
    page=1;
  }
  const ruleLabels=()=>({off:ui.memText75,explicit:ui.memText76,
    review:ui.memText77,auto:ui.memText78});
  const ruleTypes=()=>({
    preference:[ui.memText79,ui.memText80],
    personal:[ui.memText81,ui.memText82],
    solution:[ui.memText83,ui.memText84]
  });
  function ruleView(data) {
    $('memAuthor').value=data.author||'';
    $('memAuthor').placeholder=info.owner;
    $('memAuthor').oninput=syncRules;
    const list=$('learnChoices');
    list.replaceChildren();
    for(const [key,[title,hint]] of Object.entries(ruleTypes())) {
      const field=element('div','','learnChoice'), desc=element('div','');
      const label=element('label',title), chooser=document.createElement('select');
      label.htmlFor=chooser.id='choice-'+key;
      desc.append(label,element('p',hint));
      for(const value of data.options[key]) chooser.add(new Option(ruleLabels()[value],value));
      chooser.value=data.rules[key];
      chooser.onchange=syncRules;
      field.append(desc,chooser);
      list.append(field);
    }
    ruleState=data;
    syncRules();
  }
  function syncRules(){
    $('ruleSave').disabled=!changes();
    notice.textContent=changes()?ui.memText86:'';
  }
  $('ruleReset').onclick=()=>{
    if(!ruleState||busy)return;
    $('memAuthor').value='';
    for(const key of Object.keys(ruleTypes()))$('choice-'+key).value=key==='solution'?'review':'explicit';
    syncRules();
  };
  $('ruleSave').onclick=async()=>{
    if(busy||!changes()||!confirm(ui.memText87))return;
    const rules=Object.fromEntries(Object.keys(ruleTypes()).map(k=>[k,$('choice-'+k).value]));
    busy=true;
    $('learnPanel').inert=true;
    notice.textContent=ui.memText88;
    try {
      const result=await api({action:'save_rules',confirmed:true,rules,author:$('memAuthor').value,revision:ruleState.revision});
      if(!result.confirmed||Object.keys(rules).some(k=>rules[k]!==result.rules[k]))throw Error(ui.memText89);
      info.owner=result.author||result.fallback;
      ruleView(result);
      notice.textContent=ui.memText90;
    } catch(e) {
      notice.textContent=e.message+ui.memText91;
      $('ruleSave').disabled=true;
    } finally {busy=false;$('learnPanel').inert=false;}
  };
  async function load(message='',refresh=false,position=0) {
    if(busy)return;
    clearTimeout(timer);
    const ticket=++seq;
    notice.textContent=ui.memText92;
    $('memRange').textContent='';
    $('addMemory').disabled=true;
    const rules=area==='rules';
    $('addMemory').hidden=rules||area==='proposal'||area==='legacy'||(info.member&&['house','solution'].includes(area));
    $('learnPanel').hidden=!rules;
    $('memActions').hidden=rows.hidden=$('memOverview').querySelector('.memTools').hidden=rules;
    $('memIntro').textContent=rules?ui.memText93:intro()[area];
    for(const t of $('memTabs').children)t.setAttribute('aria-pressed',String(t.dataset.area===area));
    $('memBulk').hidden=$('memPages').hidden=true;
    rows.inert=true;
    try {
      if(rules){
        ruleState=null;
        $('learnChoices').replaceChildren();
        $('ruleSave').disabled=true;
        const result=await api({action:'rules'});
        if(ticket!==seq)return;
        ruleView(result);
        scroll.scrollTop=position;
        return;
      }
      const result=await api({action:'browse',area,page,refresh,size:+$('memSize').value,
        query:$('memQuery').value,topic:$('memTopic').value,owner:$('memPerson').value,
        group:$('memGroup').value,order:$('memOrder').value});
      if(ticket!==seq)return;
      display(result);
      $('addMemory').disabled=$('memSave').disabled=false;
      notice.textContent=message;
      scroll.scrollTop=position;
    } catch(e) {
      if(ticket!==seq)return;
      rows.replaceChildren();
      notice.textContent=(message?message+' ':'')+e.message;
      scroll.scrollTop=0;
    }
  }
  function switchArea(next) {
    if(!mayLeave())return;
    ruleState=null;
    area=next;rows.replaceChildren();resetFilters();load();
  }
  $('memTabs').onclick=e=>{
    const tab=e.target.closest('button');
    if(tab&&tab.dataset.area!==area)switchArea(tab.dataset.area);
  };
  $('memAll').onchange=()=>{
    for(const c of rows.querySelectorAll('input:enabled'))c.checked=$('memAll').checked;
    selected();
  };
  $('memReview').onclick=()=>{
    for(const line of rows.querySelectorAll('.memLine'))line.querySelector('details').open=line.querySelector('input').checked;
    rows.querySelector('details[open]')?.scrollIntoView({block:'nearest'});
  };
  $('memKind').onchange=scope;
  $('memPrivacy').onchange=scope;
  $('memQuery').oninput=()=>{
    clearTimeout(timer);++seq;page=1;
    timer=setTimeout(()=>load(),240);
  };
  for(const id of ['memSize','memTopic','memPerson','memGroup','memOrder'])
    $(id).onchange=()=>{page=1;load();};
  $('memPrev').onclick=()=>{--page;load();};
  $('memNext').onclick=()=>{++page;load();};
  $('memReset').onclick=()=>{resetFilters();load();};
  $('memSave').onclick=()=>{
    const text=$('memText').value.trim(), kind=$('memKind').value;
    if(!text){$('memText').focus();return;}
    const copy=editing?.metadata.kind==='legacy';
    const action=editing&&!copy?'edit':'add';
    const privacy=$('memPrivacy').value, subjects=kind==='personal'?selectedNames():[];
    if(subjects.some(n=>!/^[\p{L} .’'-]+$/u.test(n.normalize('NFC'))||!/\p{L}/u.test(n))){
      notice.textContent=ui.memText94;
      scroll.scrollTop=0; $('memSubjects').focus(); return;
    }
    const description=(privacy==='private'?ui.memText95:
      kind!=='personal'?ui.memText96:ui.memText97)+
      '\n\n'+(subjects.join(', ')||ui.memText98)+ui.memText99+info.owner;
    if(confirm((copy?ui.memText100:'')+description))
      change({action,text,kind,subjects,privacy,topic:$('memCategory').value,id:editing?.id,
              revision:editing?.metadata.revision,source:copy?editing.id:undefined},
             ui.memText101,kind==='personal'||area==='active'?'active':kind);
  };
  $('memCancel').onclick=()=>{if(mayLeave())setEditor(false);};
  $('addMemory').onclick=()=>begin();
  $('refreshMemory').onclick=()=>{if(mayLeave())load('',true,scroll.scrollTop);};
  $('openMemory').onclick=()=>{
    toggle(false);
    if(!library.hidden)return;
    if(!$('admin').hidden)closeAdmin();
    if(!$('voiceView').hidden)showVoice(false);
    library.hidden=false;
    library.parentElement.classList.add('showMemory');
    $('openMemory').setAttribute('aria-current','page');
    $('memoryTitle').focus();
    for(const opt of $('memKind').options)opt.disabled=info.member&&opt.value!=='personal';
    switchArea('active');
  };
  $('memMenu').onclick=()=>toggle(!$('rail').classList.contains('open'));
  leaveLibrary=()=>{
    if(library.hidden)return true;
    if(!mayLeave())return false;
    clearTimeout(timer);++seq;
    ruleState=null;
    setEditor(false);
    library.hidden=true;
    library.parentElement.classList.remove('showMemory');
    $('openMemory').removeAttribute('aria-current');
    rows.replaceChildren();
    people=[];shortcuts([]);$('memPerson').replaceChildren(new Option(ui.memText55,''));
    $('memTopic').replaceChildren(new Option(ui.memText54,''));
    $('memSuggestions').replaceChildren();
    resetFilters();
    return true;
  };
  $('closeMemory').onclick=()=>{if(leaveLibrary())$('question').focus();};
  $('openHelp').onclick=()=>{toggle(false);$('help').showModal();};
  $('closeHelp').onclick=()=>$('help').close();
  for (const a of $('help').querySelectorAll('a')) { a.target='_blank'; a.rel='noopener noreferrer'; }
}
