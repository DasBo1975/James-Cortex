// Run the actual adapter script against in-memory ioBroker functions.
const assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const src=fs.readFileSync(__dirname+'/../james/companion.js','utf8');
const root='0_userdata.0.Home-Services.JamesCortex.',objects={},states={},errors=[];
let incoming,tick;
async function start(code){
  await vm.runInNewContext(code,{
    async getObjectAsync(k){return objects[k]},
    async createStateAsync(k,v,force,common,native){
      assert(!force && !objects[k]);objects[k]={type:'state',common,native};
    },
    async getStateAsync(k){return states[k]},
    async setStateAsync(k,val,ack){assert(k.startsWith(root)&&ack);states[k]={val,ack}},
    on(q,fn){assert.equal(q.ack,false);assert.equal(q.id,root+'inbox');incoming=fn},
    setInterval(fn){tick=fn},log(e){errors.push(e)}
  });
}
(async()=>{
  const key='1'.repeat(24),base=root+'connections.'+key+'.';
  const row={key,status:'ready',kind:'hub',approved:3,available:5,checkedAt:1};
  async function send(links,route='A'){
    const nonce=require('node:crypto').randomBytes(16).toString('hex');
    incoming({state:{val:JSON.stringify({protocol:1,at:Date.now(),nonce,links,
      activity:{at:1,route,durationMs:120,toolMs:45,modelCalls:route==='A'?0:1}})}});
    await new Promise(resolve=>setImmediate(resolve));
    return states[root+'receipt'].val===nonce;
  }
  await start(src);assert(await send([row]));
  assert.equal(states[base+'approved'].val,3);assert.equal(states[root+'last.modelCalls'].val,0);
  const old=objects[base+'available'];old.common.custom={history:{enabled:true}};
  const ids=Object.keys(objects).sort();
  await start(src);await start(src.replaceAll('1.0.0','1.0.1'));
  assert(await send([row],'B'));assert.deepEqual(Object.keys(objects).sort(),ids);
  assert.equal(objects[base+'available'],old);assert(old.common.custom.history.enabled);
  assert(await send([],'C'));assert.equal(states[base+'status'].val,'detached');
  assert.equal(states[base+'available'].val,5);assert.equal(states[base+'attached'].val,false);
  assert(await send([row]));assert.equal(states[base+'attached'].val,true);
  states[root+'heartbeat'].val=1;tick();await new Promise(r=>setImmediate(r));
  assert.equal(states[root+'ready'].val,false);assert.deepEqual(errors,[]);
  assert.equal(await send([{...row,key:'foreign.state'}]),false);
  old.common.alias={id:'foreign.state'};assert.equal(await send([row]),false);
  assert.equal(errors.length,2);console.log('OK restart, update, A/B/C, stale, detached, reattach, history, collisions');
})().catch(e=>{console.error(e);process.exitCode=1});
