// JAMES CORTEX • ioBroker JavaScript • 1.0.0 • DasBo1975
// Keep one running copy per root. No commands, credentials or conversations.
const ROOT = "0_userdata.0.Home-Services.JamesCortex";
const VERSION = "1.0.0";
const id = key => ROOT + '.' + key;
const fields = {kind:'string', status:'string', checkedAt:'number', attached:'boolean',
                available:'number', approved:'number'};
async function ensure(key,type) {
    const name=id(key);
    let obj=await getObjectAsync(name);
    if (!obj) {
        await createStateAsync(name,undefined,false,
            {name:key,role:type==='boolean'?'indicator':'value',type,read:true,write:key==='inbox'},
            {jamesStatus:1});
        obj=await getObjectAsync(name);
    }
    if (!obj || obj.type!=='state' || obj.common.type!==type || obj.native?.jamesStatus!==1 ||
        obj.common.alias || obj.common.write!==(key==='inbox')) throw Error('Incompatible status object');
}
async function put(key,val) {
    const old=await getStateAsync(id(key));
    if (!old || old.val!==val || !old.ack) await setStateAsync(id(key),val,true);
}
const validKey=k=>/^[a-f0-9]{24}$/.test(k);
const number=n=>Number.isSafeInteger(n)&&n>=0;
async function receive(value) {
    const x=JSON.parse(value);
    if(x.protocol!==1 || !/^[a-f0-9]{32}$/.test(x.nonce) || !Array.isArray(x.links) ||
       !number(x.at) || Math.abs(Date.now()-x.at)>120000) throw Error();
    const old=JSON.parse((await getStateAsync(id('index')))?.val || '[]');
    if(!Array.isArray(old)||!old.every(validKey))throw Error();
    const current=new Set();
    for(const row of x.links){
        if(!validKey(row.key)||current.has(row.key)||!['pending','ready','error','off'].includes(row.status)||
           !/^[a-z]{2,20}$/.test(row.kind)||!number(row.checkedAt)||
           (row.approved!=null&&!number(row.approved))||(row.available!=null&&!number(row.available)))throw Error();
        current.add(row.key);
    }
    const a=x.activity;
    if(a&&(!['A','B','C','local'].includes(a.route)||
        ![a.at,a.durationMs,a.modelCalls,a.toolMs].every(number))) throw Error();
    const all=[...new Set([...old,...current])];
    for(const k of all)for(const [field,type] of Object.entries(fields))
        await ensure('connections.'+k+'.'+field,type);
    await put('index',JSON.stringify(all));
    for(const k of all){
        const row=x.links.find(r=>r.key===k), base='connections.'+k+'.';
        await put(base+'attached',!!row);
        if(!row){await put(base+'status','detached');continue}
        for(const f of ['kind','status','checkedAt','approved','available'])
            if(row[f]!=null)await put(base+f,row[f]);
    }
    if(a)for(const k of ['at','route','durationMs','modelCalls','toolMs'])await put('last.'+k,a[k]);
    await put('heartbeat',Date.now());
    await put('ready',true);
    await put('receipt',x.nonce);
}
(async()=>{
    if(!/^0_userdata\.0(?:\.[\w-]+)+$/.test(ROOT))throw Error();
    const fixed={inbox:'string',receipt:'string',version:'string',heartbeat:'number',ready:'boolean',
        index:'string','last.at':'number','last.route':'string','last.durationMs':'number',
        'last.modelCalls':'number','last.toolMs':'number'};
    for(const [k,t] of Object.entries(fixed))await ensure(k,t);
    await put('version',VERSION);
    let queue=Promise.resolve();
    const enqueue=fn=>{queue=queue.then(fn).catch(()=>log('JAMES CORTEX: status not applied','warn'))};
    const stale=async()=>{
        const hb=await getStateAsync(id('heartbeat'));
        if(!hb?.val||Date.now()-hb.val>100000)await put('ready',false);
    };
    await stale();
    on({id:id('inbox'),change:'any',ack:false},event=>enqueue(()=>receive(event.state.val)));
    setInterval(()=>enqueue(stale),15000);
})().catch(()=>log('JAMES CORTEX: check path, object types and permissions','error'));
