const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('fs');
const root=require('path').join(__dirname,'../james/'),read=f=>fs.readFileSync(root+f,'utf8');
(async()=>{
const browser=await chromium.launch({executablePath:process.env.CHROME||undefined,headless:true});
try{for(const [width,height] of [[320,640],[390,844],[844,390],[768,1024],[1024,768],[1440,900]])for(const language of ['de','en']){
const p=await browser.newPage({viewport:{width,height},hasTouch:width<1100});
let chats=['Alpha','Beta','Gamma'].map((title,i)=>({id:String(i),title,version:'1'})),config={},errors=[],server=null,selected='',probes=0,many=false;p.setDefaultTimeout(4500);p.on('pageerror',e=>errors.push(e.message));p.on('dialog',d=>d.accept());
let member=false;
const view=()=>({personal:{name:'Example',admin:!member,devices:member?'read':'control',defaultLanguage:language,language:null},general:{name:'Demo',zone:'Europe/Berlin',language},items:[{key:'db',label:'SQLite',state:'ready',at:null,steps:[]},...(many?Array.from({length:6},(_,i)=>({key:'example'+i,label:'Demo '+i,state:'pending',steps:[]})):[]),...(config.address?[{key:'io',label:'ioBroker',state:'ready',at:null,steps:['TLS']}]:[])],labels:JSON.parse(read('locales/'+language+'.json'))});
await p.route('**/*',async r=>{
 let path=new URL(r.request().url()).pathname.slice(1);
 if(!path.startsWith('api/')){if(!['app','app.js','voices.js','style.css','setup.json','setup.html','setup.js','setup.css'].includes(path))return r.abort();return r.fulfill({body:read('web/'+(path==='app'?'index.html':path)),contentType:path==='app'||path==='setup.html'?'text/html; charset=utf-8':path.endsWith('.css')?'text/css':path.endsWith('.json')?'application/json':'application/javascript'})}
 const d=r.request().postDataJSON()||{};let json={};
 switch(path.slice(4)){
 case 'memory':{
  const item={id:'synthetic',title:'Robin · Café',topic:'Demo',subjects:['Robin'],owner:'user:1',kind:'personal',group_name:'Robin',privacy:'private',modified:'2026-01-15T12:15:00Z'};
  const rules={personal:'explicit',preference:'explicit',solution:'review'};
  const modes=['off','explicit','review','auto'];
  if(d.action==='rules')json={rules,revision:'0',options:{personal:modes.slice(0,3),preference:modes,solution:modes}};
  else if(d.action==='detail')json={id:item.id,text:item.title,metadata:item};
  else json={items:[item],counts:{active:1,proposal:0,legacy:0,solution:0,house:0},people:['Robin'],topics:['Demo'],total:1,page:1,pages:1};
  break;
 }
 case 'voices':json={items:[],rooms:[],defaults:{},networks:[]};break;
 case 'conversations':
   if(d.action==='search')json={ids:chats.filter(t=>t.title.toLowerCase().includes(d.query)).map(t=>t.id)};
   else{assert.equal(d.confirmed,true);chats=chats.filter(t=>!Object.hasOwn(d.snapshot,t.id));json={removed:Object.keys(d.snapshot).length}}
   break;
 case 'progress':json={text:'Progress'};break;
 case 'ask':{
   if(width===390)await new Promise(ok=>setTimeout(ok,1750));
   const parts=['## Demo\n---\n**','safe**\n- One\n- Two\n\n| X | Y |\n','| --- | --- |\n| 1 | <img src=x onerror=alert()> |'];
   return r.fulfill({contentType:'application/x-ndjson',body:[{chat:'t'},...parts.map(delta=>({delta})),{state:'done',stats:{actions:[],route:'C'}}].map(x=>JSON.stringify(x)+'\n').join('')})
 }
 case 'settings':case 'check':if(d.language)language=d.language;json=view();break;
 case 'databases':json={active:{id:'active'},profiles:[]};break;
 case 'sources':json=d.action==='probe'?{choices:['research.sample'],details:[{name:'research.sample',description:'Measurements from the selected station',enabled:true,saved:false},{name:'get_unknown',enabled:false}],ticket:'demo'}:{servers:[],id:'',url:'',revision:'',tools:[]};break;
 case 'info':json={sourceManager:!member,member,modelManager:!member,defaultModel:selected,models:server?.models||[],chats,lab:true,brokerAvailable:!member,version:'M3',memory:true,operator:'user:1',owner:'Robin',devices:true,speech:false};break;
 case 'models':
 if(['discover','progress','cancel'].includes(d.action)){
   json={search:'job',done:1,total:8,state:d.action==='cancel'?'cancelled':'running',hits:[{group:'protected',address:'http://demo.local:8080',state:'mPossible',path:'/v1/models'},{group:'confirmed',address:'https://demo.local:8080',provider:'mLlama',state:'mCatalog',path:'/v1/models',models:{'Long-model-name-0123456789-0123456789-0123456789.gguf':'loaded',second:'unloaded'}},{group:'other',address:'https://web.local:443',state:'mUntrusted'}]};break;
 }
 if(d.action==='probe'){probes++;json={choices:{'Example-Long-Model-Name-quantized-0123456789-0123456789-0123456789':'listed'},ticket:'a',options:['temperature','top_p','cache_prompt','usage']};break}
 if(d.action==='save')server={...d,id:'one',options:[],access:{unavailable:['temperature','usage'],observed:'sample',defaults:{[d.models[0].upstream]:{temperature:0.75}}},address:'https://demo.local:8080',models:d.models.map(m=>({...m,id:'model1'}))};
 if(d.action==='default')selected=d.model;
 if(d.action==='remove'){server=null;selected=''}
 json={servers:server?[server]:[],default:selected,typical:[8080,11434,1234,8000,443,8443],networks:['192.168.10.0/24'],revision:0};break;
 case 'session':json={admin:!member,first:true};break;
 case 'devices':json={revision:1,rooms:['Demo'],connected:true,points:[{id:'sample.0.light',key:'k',target:'sample.0.light',role:'switch.light',name:'Demo',aliases:[],function:'Power',writable:true}]};break;
 case 'accounts':json={users:[{name:'Demo',id:1,admin:true,status:'active'}],listing:true};break;
 case 'companion':json={version:'1.0.0',code:read('companion.js'),path:'0_userdata.0.Home-Services.JamesCortex',links:[],enabled:false};break;
 case 'broker':if(d.action==='view')json={config};
 if(d.action==='discover')json={categories:['enum.empty','enum.example'],ticket:'ticket',message:'OK'};
 if(d.action==='preview')json={points:[{id:'sample.0.light',role:'switch.light',name:'Light',room:'Demo',writable:true,target:'sample.0.light'}]};
 if(d.action==='save'||d.action==='remove'){config=d.action==='save'?{address:'https://example.test:8087',category:d.category,user:'demo'}:{};json={config,settings:view()}}break;
 }return r.fulfill({json})
});
try{
const fits=async sel=>{
 const bad=await p.evaluate(sel=>{
   const el=document.querySelector(sel);
   const fields=[...el.querySelectorAll('button,input,textarea,select')].filter(n=>n.getClientRects().length&&!n.closest('details:not([open])'));
   let errors=[];
   if(el.scrollWidth>el.clientWidth+1||document.documentElement.scrollWidth>innerWidth+1)errors.push('overflow '+sel);
   for(const [i,node] of fields.entries()){
     const r=node.getBoundingClientRect();
     if(node.tagName==='BUTTON'&&node.scrollWidth>node.clientWidth+1)errors.push('cut '+node.id);
     for(const other of fields.slice(i+1)){
       const b=other.getBoundingClientRect();
       if(Math.min(r.right,b.right)-Math.max(r.left,b.left)>1&&Math.min(r.bottom,b.bottom)-Math.max(r.top,b.top)>1)errors.push('overlap '+sel+' '+(node.id||node.outerHTML.slice(0,55))+' '+(other.id||other.outerHTML.slice(0,55)));
     }
   }
   return errors;
 },sel);assert.deepEqual(bad,[])};
await p.goto('https://m3.invalid/setup.html');await p.waitForSelector('#wizard');await p.selectOption('#lang',language);await p.fill('#pass','a');await fits('main');
await p.goto('https://m3.invalid/app');await p.waitForSelector('#version:not(:empty)',{state:'attached'});
const click=id=>p.click('#'+id);if(width<=760)await click('menu');await click('openHelp');await fits('#help');await click('closeHelp');
if(width<=760)await click('menu');
await click('openMemory');
await p.waitForSelector('.memPrivate');
assert.equal(await p.innerText('#memoryTitle'),language==='de'?'Gedächtnis':'Memory');
async function memoryView(name){
 await p.locator('#memScroll').evaluate((el,n)=>{el.scrollTop=0;if(n==='detail')el.querySelector('summary.memSummary,.memItem summary').scrollIntoView({block:'start'});},name);
 await fits('#library .memHead');
 await fits('#memScroll');
 assert.ok(await p.evaluate(()=>document.querySelector('#memScroll').getBoundingClientRect().top>=document.querySelector('#library .memHead').getBoundingClientRect().bottom-1));
 if(process.env.JAMES_VISUAL_DIR){
  fs.mkdirSync(process.env.JAMES_VISUAL_DIR,{recursive:true});
  await p.locator('#library').screenshot({path:process.env.JAMES_VISUAL_DIR+'/'+language+'-'+width+'-'+name+'.png'});
 }
}
await memoryView('library');
await p.click('.memItem summary');await p.waitForSelector('.memDetail dl');await memoryView('detail');
await click('addMemory');await memoryView('editor');await click('memCancel');
await p.click('[data-area="rules"]');await p.waitForSelector('#choice-personal');
await memoryView('rules');await click('closeMemory');
if(width<=760)await click('menu');await click('adminOpen');await fits('#admin');
assert.equal(await p.locator('#sections button').count(),6);
if(process.env.JAMES_VISUAL_DIR){
 const dir=process.env.JAMES_VISUAL_DIR;
 fs.mkdirSync(dir,{recursive:true});
 for(const key of ['general','connections','models','speech','satellites','manage']){
  await p.click('[data-page-key="'+key+'"]');
  if(key==='speech'||key==='satellites'){
   await p.waitForSelector('#admin [data-page="'+key+'"] .addEntry');
   await p.click('#admin [data-page="'+key+'"] .inlineHelp');
  }
  await fits('#admin');
  await p.locator('#admin').screenshot({path:dir+'/'+language+'-'+width+'-'+key+'.png'});
 }
 await p.close();continue;
}
for(const [key,id] of [['speech','vServices'],['satellites','vSites']]){
 await p.click('[data-page-key="'+key+'"]');
 await p.click('#'+id+' .vButtons button');
 if(key==='speech'){
  await p.selectOption('#vServices .vRows select >> nth=1','https');
  await p.click('#vServices .vRows summary:visible');
 }
 await fits('#admin');
}
await p.click('[data-page-key="models"]');
await p.click('#modelPanel details summary');await p.selectOption('#modelNetwork','');
await p.fill('#modelRange','192.168.10.2-192.168.10.9');await p.fill('#modelPort','9001');
await click('findModels');await p.waitForSelector('#modelHits .protected button');await p.click('#modelHits .other summary');
assert.equal(await p.locator('#modelHits .other button').count(),0);
assert.equal(await p.locator('#modelHits .confirmed li').count(),2);await fits('#admin');
await click('cancelSearch');await p.waitForSelector('#findModels');
assert.equal(await p.locator('#modelProgress').getAttribute('max'),'8');
await p.click('#modelHits .protected button');assert(await p.isChecked('#modelAuth'));assert.equal(await p.inputValue('#modelKey'),'');
assert.equal(await p.inputValue('#modelURL'),'http://demo.local:8080');await click('cancelModels');
await click('addModelServer');
await p.fill('#modelName','Example');await p.fill('#modelURL','https://demo.local:8080');
await click('modelAuth');await p.waitForSelector('#modelKey');await click('modelAuth');
assert.equal(probes,0);await click('probeModels');await p.click('#modelChoices input[type=checkbox]');
await p.click('#modelChoices details > summary:first-child',{strict:false});
await p.locator('#modelChoices .paramHelp summary').first().click();
await p.locator('#modelChoices details .modelToggle input').check();
const extra=p.locator('#modelChoices details .general').last().locator('input').first();
await extra.fill('0.7');await fits('#admin');await p.locator('#modelChoices details button').first().click();
assert(!await p.locator('#modelChoices details .modelToggle input').isChecked());assert.equal(await extra.inputValue(),'');
await click('saveModels');await p.waitForSelector('#defaultModel');
await p.locator('#modelCards details summary').first().click();
await p.locator('#modelCards .connectionCard details summary').first().click();
assert.equal(await p.locator('#modelCards .modelReport .paramHelp').count(),2);
assert.equal(await p.locator('#modelCards details .modelToggle').count(),0);
assert((await p.locator('#modelCards .modelReport').textContent()).includes('sample'));
await fits('#admin');
await p.selectOption('#defaultModel','model1');await click('saveDefault');await p.waitForFunction(()=>document.querySelector('#model').value==='model1');
await fits('#admin');await click('adminBack');await fits('main header');
if(width<=760)await click('menu');await click('adminOpen');await p.click('[data-page-key="models"]');
await p.click('#modelCards .connectionCard > summary');await p.click('#modelCards [data-action=remove]');await p.waitForSelector('#modelCards .connectionCard',{state:'detached'});
await p.click('[data-page-key="connections"]');await p.waitForSelector('#sys-db');
assert(await p.isHidden('#ioExpected'));assert(await p.isHidden('#srcURL'));await fits('#admin');
const addType=async k=>{await click('connectionAdd');await p.click('#typeButtons [data-kind="'+k+'"]')};
await addType('db');await p.waitForSelector('#dbHost');await fits('#admin');await click('connectionBack');
await addType('mcp');await p.fill('#srcURL','https://hub.example/mcp');await click('srcProbe');await p.waitForSelector('#srcTools input');await fits('#admin');await click('connectionBack');
await addType('io');await p.waitForSelector('#ioExpected');assert.equal(await p.inputValue('#ioTransport'),'ws');await click('ioTransportInfo');await fits('#admin');await p.selectOption('#ioTransport','simple');
assert.equal(await p.inputValue('#ioExpected'),'enum.james');
if(width<1100)await p.tap('#categoryInfo');else await p.hover('#categoryInfo');
await p.waitForSelector('#categoryHelp');assert.equal(await p.evaluate(()=>document.querySelector('#admin').scrollWidth<=document.querySelector('#admin').clientWidth),true);
await fits('#admin');
await click('ioAuth');assert(await p.isHidden('#ioUser'));assert(await p.isHidden('#ioPassword'));
await click('discover');await p.waitForSelector('#category button');assert(await p.isDisabled('#connect'));await p.locator('#category button').last().click();
await click('connect');await p.waitForSelector('#applyPoints');await fits('#admin');many=true;await click('applyPoints');await p.waitForSelector('#sys-io');await click('adminBack');await p.waitForSelector('.compactStatus');await fits('#connections');await p.click('.compactStatus');if(!await p.isVisible('#sys-io [data-action=edit]'))await p.click('#sys-io > summary');await p.click('#sys-io .companion > summary');await p.waitForFunction(()=>document.querySelector('.helperBody textarea').value.length>100);await p.click('.helperInfo');await p.click('.helperBody details summary');await fits('#admin');assert(await p.locator('.helperBody ol').isVisible());assert(await p.locator('#sys-io .checkStamp').evaluate(n=>n.getBoundingClientRect().top>=n.previousElementSibling.getBoundingClientRect().bottom));await p.click('#sys-io [data-action=edit]');assert.equal(await p.inputValue('#ioExpected'),'enum.example');
await click('removeIO');await p.waitForSelector('#sys-io',{state:'detached'});
await p.click('[data-page-key="manage"]');await click('accountsTitle');await click('createUser');await p.waitForSelector('#accountForm input');await fits('#admin');await click('adminBack');
if(width<=760)await click('menu');await click('managePoints');await p.waitForSelector('#roomBody .banner button');await fits('#devices');
await p.click('#roomBody .banner button');await p.click('#roomBody .pick');await p.click('#roomBody .actions button');await p.waitForSelector('#roomBody .roomChoice');await fits('#devices');await click('closePoints');await p.waitForSelector('#feed');if(width<=760)await click('menu');
await p.click('#conversations summary');await p.fill('#filter','beta');await p.waitForFunction(()=>document.querySelectorAll('#list button').length===1);
await click('markChats');await p.check('#list input');await click('dropChats');await p.waitForFunction(()=>document.querySelector('#chatCount').textContent==='2');
await click('markChats');await click('dropAll');await p.waitForFunction(()=>document.querySelector('#chatCount').textContent==='0');
await p.click('#conversations summary');if(width<=760)await p.evaluate(()=>toggle(false));
await p.fill('#question','Hello');await click('send');
if(width===390)await p.waitForSelector('#feedback:not([hidden])');
await p.waitForSelector('.answer table');
for(const selector of ['hr','h2','strong','ul li','tbody td'])assert(await p.locator('.answer '+selector).count()>0);
assert.equal(await p.locator('.answer img').count(),0);
assert(await p.isHidden('#feedback'));await fits('#feed');
member=true;
await p.reload();await p.waitForSelector('#version:not(:empty)',{state:'attached'});
if(width<=760)await click('menu');await click('adminOpen');await fits('#admin');
assert(await p.isVisible('#myLanguage'));assert(await p.isHidden('#installation'));
assert(await p.isHidden('#sections'));assert(await p.isHidden('#edit'));
assert.deepEqual(errors,[]);console.log('OK',width,height,language)
}catch(e){console.log(width,language,errors,e.message.slice(0,250));process.exitCode=1}finally{await p.close()}
}}finally{await browser.close()}})()
