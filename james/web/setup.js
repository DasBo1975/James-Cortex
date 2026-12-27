const $=id=>document.getElementById(id);
let stage=0,labels={},mode='login',busy=false,state={};
$('zone').value=Intl.DateTimeFormat().resolvedOptions().timeZone||'UTC';
function rate(t,login){
  const value=$('pass').value.normalize('NFKC').toLowerCase();
  const box=$('strength');
  box.hidden=login||!value;
  if(box.hidden)return;
  const length=Array.from(value).length;
  const predictable=/^(?:passw[oö]r[dt]|password|qwert[zya]|admin|james|letmein|123456|abcdef|welcome|willkommen)[\d!?.]*$/u.test(value)
    || /^(.{1,8})\1+$/u.test(value) || new Set(value).size<4
    || value===$('username').value.toLowerCase();
  const level=predictable||length<8?0:length<12?1:length<16?2:3;
  box.dataset.level=level;
  $('score').textContent=t.strength[level];
  $('tip').textContent=level<2?t.suggest:t.unique;
}
function render(){
  const l=$('lang').value,t=labels[l],first=mode==='claim',login=mode==='login';
  document.documentElement.lang=l;
  document.querySelectorAll('[data-i]').forEach(x=>x.textContent=t[x.dataset.i]);
  $('progress').textContent=stage||first?(stage+1)+' / 3  ·  '+t.steps[stage]:t[mode];
  document.querySelectorAll('i').forEach((el,i)=>el.classList.toggle('on',i<=stage));
  $('heading').textContent=stage?t.steps[stage]:t[mode];
  $('subtitle').textContent=stage?t.intro[stage]:t[mode+'Help'];
  $('submit').textContent=stage?t.actions[stage]:first?t.create:login?t.signin:t.register;
  $('setup').hidden=!stage;$('login').hidden=!!stage;
  rate(t,login);$('againBox').hidden=$('rules').hidden=login;
  const choose=login&&!stage&&state.names?.length>1;
  $('pickBox').hidden=!choose;$('nameBox').hidden=!!choose;$('pick').required=!!choose;
  if(choose){
    if(!$('pick').options.length){
      $('pick').add(new Option(t.choose,''));
      for(const name of state.names)$('pick').add(new Option(name,name));
    }
    $('pick').options[0].textContent=t.choose;
  }
  $('pass').autocomplete=login?'current-password':'new-password';
  for(const id of ['username','pass','again'])$(id).required=!stage&&(!$(id).parentElement.hidden);
  $('pg').hidden=$('db').value!=='pg';
  $('skip').hidden=!stage;$('change').hidden=!!stage||first||!state.registration;
  $('change').textContent=login?t.register:t.signin;
  for(const el of document.querySelectorAll('button,input,select,textarea'))el.disabled=busy;
  $('wizard').hidden=false;
}
async function request(path,data){
  const res=await fetch('/api/'+path,data?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}:{});
  const body=await res.json();
  if(!res.ok||body.error)throw Error(body.error||'offline');
  return body;
}
async function refresh(){
  state=await request('session');
  if(state.signed&&state.ready)return location.replace('/app');
  mode=state.first?'claim':'login';stage=state.signed?1:0;
}
$('wizard').oninput=()=>{if(stage===2)stage=1;$('result').textContent='';render()};
$('lang').onchange=()=>{localStorage.setItem('lang',$('lang').value);$('result').textContent='';render()};
$('pick').onchange=()=>{$('pass').value='';if($('pick').value)$('pass').focus()};
$('change').onclick=()=>{mode=mode==='login'?'register':'login';$('wizard').reset();$('result').textContent='';render()};
async function submit(skip){
  if(busy)return;
  busy=true;render();const t=labels[$('lang').value];$('result').textContent=t.checking;
  try{
    if(stage===0){
      if(mode!=='login'&&$('again').value!==$('pass').value)throw Error('mismatch');
      const action=mode;
      await request(action,{name:$('pickBox').hidden?$('username').value:$('pick').value,password:$('pass').value});
      $('pass').value=$('again').value='';
      await refresh();
      $('result').textContent=action==='login'?'':action==='claim'?t.done:t.waiting;
    }else{
      const data={language:$('lang').value,apply:skip||stage===2};
      if(skip)Object.assign(data,{db:'sqlite',zone:Intl.DateTimeFormat().resolvedOptions().timeZone||'UTC',name:'James'});
      else for(const field of ['db','zone','name','host','port','user','password','database','pem'])data[field]=$(field).value;
      await request('setup',data);
      if(data.apply)return location.replace('/app');
      stage=2;$('result').textContent=t.ok;
    }
    $('result').className='';
  }catch(err){$('result').className='error';$('result').textContent=t[err.message]||t.offline}
  finally{busy=false;render()}
}
$('wizard').onsubmit=e=>{e.preventDefault();submit(false)};
$('skip').onclick=()=>submit(true);
$('lang').value=localStorage.getItem('lang')||(navigator.language.startsWith('en')?'en':'de');
fetch('/setup.json').then(r=>r.json()).then(async data=>{labels=data;await refresh();render()}).catch(err=>{$('lang').disabled=true;$('heading').textContent=labels[$('lang').value]?.[err.message]||labels[$('lang').value]?.offline||'Offline'});
window.addEventListener('pageshow',e=>{if(e.persisted)location.reload()});
