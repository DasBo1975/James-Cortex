// Deterministic replay of verified fragments. No server, personal data or model required.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(require.resolve('../james/web/app.js'),'utf8');
const code=source.slice(source.indexOf('function streamView('),source.indexOf('function append(t)'));
function replay(events,stop,reduced=false){
  const updates=[],feed={scrollHeight:900,clientHeight:100,scrollTop:0};
  let now=0,frame=null,result='';
  const node={data:'',get length(){return this.data.length},appendData(v){
    if(!v)return;
    this.data+=v;assert(!/[\uD800-\uDBFF]$/.test(this.data));updates.push(now);
  }};
  const create=vm.runInNewContext(code+';streamView',{
    $:()=>feed,document:{createTextNode:()=>node},performance:{now:()=>now},
    matchMedia:()=>({matches:reduced}),requestAnimationFrame:f=>{frame=f;return 1},
    cancelAnimationFrame:()=>{frame=null},bottom:()=>assert.fail('user scrolled up'),
    formatAnswer:(a,value)=>{result=value}
  });
  const view=create({append(){}});let i=0,received='';
  for(now=0;now<stop;now+=16){
    while(i<events.length&&events[i][0]<=now){
      const text=events[i++][1];received+=text;view.add(text)
    }
    const f=frame;frame=null;if(f)f(now);
    assert(received.startsWith(node.data));
  }
  view.finish();
  assert.equal(result,received);assert(!frame);
  return updates;
}
const sample=Array.from({length:6},(_,i)=>[i*2000,'An example with 🙂 and spaces. '.repeat(3)]);
const stamps=replay(sample,12000);
assert.equal(stamps[0],0);
const gap=Math.max(...stamps.slice(1).map((v,i)=>v-stamps[i]));
assert(gap<100);assert.equal(replay(sample,12000,true).length,6);
assert.equal(replay([[0,'Instant']],0).length,0);
replay([[0,'Immediate answer']],16);replay(sample,512);
console.log('Frame updates',stamps.length,'largest gap (ms)',gap);
const uneven=[[0,49],[1132,31],[4765,130],[4900,2],[7612,151],[10200,99],[13007,90],
  [15929,106],[15988,2],[19260,128],[20788,51],[20950,2],[22642,61]];
const ticks=replay(uneven.map(([at,n])=>[at,'a'.repeat(n)]),22658);
assert(Math.max(...ticks.slice(1).map((v,i)=>v-ticks[i]))<1000);
