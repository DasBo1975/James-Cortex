'use strict';

// Reusable PEM chooser. Only new files leave the browser. No secret is read back.
function connectionCertificates(parent,old){
  const area=element('details',''), files={};
  area.append(element('summary',ui.vCert),element('p',ui.vCertHelp));
  for(const [key,label] of Object.entries({ca:ui.vCa,cert:ui.vCrt,key:ui.vKey})){
    const row=element('label',label+(old[key==='ca'?'ca':'client']?' · '+ui.vStored:''));
    const input=files[key]=element('input','');
    input.type='file';input.accept='.pem,.crt,.key,.cer';row.append(input);area.append(row);
  }
  const clear=element('input','');clear.type='checkbox';
  const reset=element('label',ui.vClear);reset.append(clear);area.append(reset);parent.append(area);
  return {area,read:async()=>{
    if(area.hidden)return {};
    const tls={clear:clear.checked};
    for(const [k,node] of Object.entries(files)){
      if(node.files.length)tls[k]=await node.files[0].text();
    }
    return tls;
  }};
}

(()=>{
  let state,recording,selected='';
  const msg=(node,e)=>{node.textContent=e.message||ui.vInvalid;node.classList.add('error')};
  async function call(action,data={}){
    const r=await (await request('voices',{action,...data})).json();
    if(r.problem)throw Error(ui[r.problem]||ui.vInvalid);
    return r;
  }
  function button(parent,title,fn,out){
    const b=element('button',title);b.type='button';parent.append(b);
    b.onclick=async()=>{
      b.disabled=true;
      out.classList.remove('error');
      try{await fn(b)}catch(e){msg(out,e)}finally{b.disabled=false}
    };
    return b;
  }
  function field(parent,title,value='',options=null){
    const label=element('label',title),node=element(options?'select':'input','');
    if(options)for(const [id,name] of options)node.add(new Option(name,id));
    if(value!==undefined)node.value=value;
    label.append(node);parent.append(label);
    return node;
  }

  const group=(parent,cls='vGrid')=>{
    const node=element('div','',cls);parent.append(node);return node;
  };
  function player(node,result,volume=1){
    if(!result.wav)return;
    if(node.src)URL.revokeObjectURL(node.src);
    const bytes=Uint8Array.from(atob(result.wav),c=>c.charCodeAt(0));
    node.src=URL.createObjectURL(new Blob([bytes],{type:'audio/wav'}));
    node.volume=volume;node.hidden=false;node.play().catch(()=>{});
  }
  function updateChat(){
    const choices=state.items.filter(x=>x.role==='satellite'&&x.enabled&&!x.serial);
    $('vChat').hidden=!choices.length||!state.defaults.stt;
    const loc=$('vLocation');
    const before=loc.value;
    loc.setAttribute('aria-label',ui.vsatellite);
    loc.replaceChildren(...choices.map(x=>new Option([x.name,x.room].filter(Boolean).join(' · '),x.id)));
    if(choices.some(x=>x.id===before))loc.value=before;
    $('vTalk').textContent=ui.vTalk;
  }
  async function record(b,out){
    if(recording)throw Error(ui.vPending);
    let stream,ctx,timer;
    try{
      recording=true;
      stream=await navigator.mediaDevices.getUserMedia({audio:true});
      ctx=new AudioContext({sampleRate:16000});
      await ctx.resume();
      const src=ctx.createMediaStreamSource(stream),buf=ctx.createScriptProcessor(2048,1,1);
      const data=new Int16Array(480000);
      let offset=0;
      const end=new Promise(resolve=>{
        timer=setTimeout(resolve,30000);
        b.textContent=ui.vEnd;b.disabled=false;out.textContent=ui.vPending;
        b.onclick=()=>resolve();
        buf.onaudioprocess=e=>{
          for(const n of e.inputBuffer.getChannelData(0)){
            if(offset===data.length){resolve();break}
            data[offset++]=Math.max(-32768,Math.min(32767,Math.round(n*32767)));
          }
        };
      });
      src.connect(buf);buf.connect(ctx.destination);
      await end;
      let s='';
      const pcm=new Uint8Array(data.buffer,0,offset*2);
      for(let i=0;i<pcm.length;i+=8192)s+=String.fromCharCode(...pcm.subarray(i,i+8192));
      return btoa(s);
    }catch{throw Error(ui.vMicError)}
    finally{
      clearTimeout(timer);stream?.getTracks().forEach(t=>t.stop());ctx?.close();recording=false;
    }
  }
  async function microphone(b,out,row,test){
    const title=b.textContent,click=b.onclick;
    if(!row||!row.enabled)throw Error(ui.vAccess);
    if(!test&&$('question').value.trim())throw Error(ui.vDraft);
    if(row.url&&!confirm(ui.vRemote))return;
    b.disabled=true;
    try{
      const pcm=row.url?null:await record(b,out);
      b.disabled=true;out.textContent=ui.vWait;
      const r=await call('recognize',{pcm,id:row.id});
      if(!r.text)throw Error(ui.vEmpty);
      out.textContent=(test?ui.vResult+' · ':'')+r.text+' · '+r.ms+' ms';
      if(test||loading||$('question').value.trim()||!confirm(ui.vSend+'\n\n'+r.text))return;
      $('question').value=r.text;
      await form.onsubmit({preventDefault(){},voice:{id:row.id,ms:r.ms,model:r.model}});
    }finally{b.textContent=title;b.onclick=click;b.disabled=false}
  }
  $('vTalk').onclick=()=>microphone($('vTalk'),$('vHint'),state.items.find(i=>i.id===$('vLocation').value),false)
    .catch(e=>msg($('vHint'),e));
  window.voiceReply=async(voice,turn)=>{
    if(!state.defaults.tts)return;
    const out=$('vHint');
    try{
      const result=await call('speak',{id:voice.id,turn});
      player($('vSound'),result,state.items.find(i=>i.id===voice.id)?.volume);
      out.textContent=(result.fallback?ui.vFallback:ui.vtts)+' · '+result.ms+' ms';
    }catch(e){msg(out,e)}
  };
  function search(box,site,open){
    const area=element('details','','settingsSearch');area.append(element('summary',ui.mDiscover));box.append(area);
    const row=group(area);
    const scope=field(row,ui.vScope,state.networks[0]||'');
    const scheme=field(row,ui.vType,'wyoming',site?[['wyoming',ui.vNetwork]]:[['wyoming',ui.vNetwork],['https','Supertonic HTTPS']]);
    const port=field(row,ui.vPort,site?'10700':'10300');
    scheme.onchange=()=>port.value=scheme.value==='https'?'7788':site?'10700':'10300';
    const bar=group(area,'settingsActions'),out=element('output',''),hits=group(area,'vRows');
    const meter=element('progress','','searchMeter');meter.hidden=true;meter.setAttribute('aria-label',ui.mDiscover);hits.before(meter);
    const run=button(bar,ui.mFind,async()=>{
      hits.replaceChildren();out.textContent=ui.vWait;
      await call('search',{scope:scope.value,port:port.value,scheme:scheme.value});
      stop.hidden=false;meter.hidden=false;meter.removeAttribute('value');
      try{
        while(!stop.hidden){
          await new Promise(resolve=>setTimeout(resolve,450));
          if(stop.hidden)break;
          const r=await call('poll');
          meter.max=r.total;meter.value=r.done;
          out.textContent=r.done+' / '+r.total;
          hits.replaceChildren();
          for(const h of r.found){
            if(!h.problem&&(site?!h.roles.includes('satellite'):!h.roles.some(k=>k!=='satellite')))continue;
            const line=group(hits,'vButtons');
            line.append(element('span',h.url+' · '+(h.problem?ui[h.problem]:h.roles.map(k=>ui['v'+k]).join(', '))));
            button(line,ui.vUse,()=>open({url:h.url,role:site?'satellite':h.roles[0]}),out);
          }
          if(r.end){if(!hits.children.length)hits.textContent=ui.vNoResults;break}
        }
      }finally{stop.hidden=true;meter.hidden=true}
    },out);
    const stop=button(bar,ui.vStop,async()=>{stop.hidden=true;await call('cancel');run.disabled=false},out);
    run.classList.add('primary');stop.hidden=true;bar.append(out);
  }
  function editor(box,site,old={}){
    box.replaceChildren();
    const first=group(box);
    const name=field(first,ui.vName,old.name||'');
    const role=field(first,ui.vType,site?'satellite':old.role==='tts'?'tts':'stt',
      site?[['satellite',ui.vsatellite]]:[['stt',ui.vstt],['tts',ui.vtts]]);
    role.disabled=!!old.id;
    const mode=field(first,ui.vType,site?(old.serial?'bridge':old.url?'wyoming':'browser'):old.url?.startsWith('https:')?'https':'wyoming',
      site?[['browser',ui.vBrowser],['bridge',ui.vBridge],['wyoming',ui.vNetwork]]:[['wyoming',ui.vNetwork],['https','Supertonic HTTPS']]);
    const pairing=group(box);
    const helpRow=group(pairing,'helpLine');
    helpRow.append(element('strong',ui.vBridge));inlineHelp(helpRow,ui.vBridgeHelp);
    const serial=field(pairing,ui.vSerial,old.serial||'');
    if(old.id&&site){mode.disabled=true;serial.readOnly=true}
    const uid=field(pairing,ui.vUser,old.uid||'',[['',ui.vNone],...Object.entries(state.accounts||{})]);
    const port=field(pairing,ui.vPort,old.port||9450);
    const peer=field(pairing,ui.vPeer+(old.serial?' · '+ui.vStored:''));peer.type='file';
    const url=field(first,ui.vAddress,old.url||'');
    const tls=connectionCertificates(box,old);
    const result=element('output',''),params=group(box),actions=group(box,'vButtons');
    const preview=group(box,'vRows'),audio=element('audio','');audio.controls=true;audio.hidden=true;
    const text=field(preview,ui.vAudio,ui.vSample);
    const controls=group(preview,'vButtons');
    preview.append(audio);
    const reset=()=>{params.replaceChildren();draft=()=>({});result.textContent=ui.vUnknown;
      pairing.hidden=mode.value!=='bridge';url.parentElement.hidden=['browser','bridge'].includes(mode.value);tls.area.hidden=mode.value!=='https';
      preview.hidden=role.value!=='tts';url.placeholder=mode.value==='https'?'https://…:7788':'wyoming://…:'+(site?'10700':role.value==='tts'?'10200':'10300')};
    let draft;
    function populate(spec,values){
      params.replaceChildren();
      const keys=Object.keys(spec.models);
      const model=field(params,ui.vModel,keys.includes(values.voice)?values.voice:keys[0],keys.map(v=>[v,v]));
      const lang=field(params,ui.vLang,'',[]);
      model.onchange=()=>{
        const codes=spec.models[model.value];
        lang.replaceChildren(...codes.map(v=>new Option(v==='auto'?ui.vAuto:v,v)));
        if(codes.includes(values.lang))lang.value=values.lang;
      };
      model.onchange();
      const inputs={};
      for(const [key,[min,max,step,def]] of Object.entries(spec.params)){
        const n=inputs[key]=field(params,key==='speed'?ui.vSpeed:key==='steps'?ui.vSteps:ui.vPause,values.params?.[key]??def);
        Object.assign(n,{type:'number',min,max,step});
      }
      if(Object.keys(inputs).length)button(params,ui.vReset,()=>{for(const k in inputs)inputs[k].value=spec.params[k][3]},result);
      draft=()=>({voice:model.value,lang:lang.value,params:Object.fromEntries(Object.entries(inputs).map(([k,n])=>[k,n.valueAsNumber]))});
    }
    reset();
    if(!site&&old.spec)populate(old.spec,old);
    let room,enabled,volume;
    if(site){
      room=field(first,ui.vRoom,old.room||'',[['',ui.vNone],...state.rooms.map(v=>[v,v])]);
      enabled=field(first,ui.vOn);enabled.type='checkbox';enabled.checked=old.enabled??true;
      volume=field(first,ui.vVolume,old.volume??1);Object.assign(volume,{type:'range',min:0,max:1,step:0.05});
      volume.parentElement.hidden=mode.value!=='browser';
    }
    role.onchange=reset;url.oninput=reset;
    mode.onchange=()=>{if(site)volume.parentElement.hidden=mode.value!=='browser';url.value='';reset()};
    const data=async()=>({id:old.id,name:name.value.trim(),...(mode.value==='bridge'?{serial:serial.value.trim(),uid:uid.value,port:port.value,peer:await peer.files[0]?.text()}:{}),url:url.parentElement.hidden?'':url.value.trim(),
      role:role.value,tls:await tls.read(),room:room?.value,enabled:enabled?.checked,volume:volume?.valueAsNumber,...draft()});
    const check=button(actions,ui.vCheck,async()=>{
      result.textContent=ui.vWait;
      const reply=await call('probe',await data()),spec=reply.specs[role.value];
      if(!spec)throw Error(ui.vInvalid);
      if(!site)populate(spec,old);
      result.textContent=ui.vReady+' · '+reply.ms+' ms';
    },result);
    check.hidden=url.parentElement.hidden;
    mode.addEventListener('change',()=>check.hidden=url.parentElement.hidden);
    button(actions,ui.vSave,async()=>{
      const values=await data();
      if(mode.value==='bridge'&&!values.serial)throw Error(ui.vInvalid);
      if(!site&&!values.voice)throw Error(ui.vChoose);
      await call('save',values);await window.voicePanel(site?'satellites':'speech');
    },result);
    button(actions,ui.vStop,()=>box.replaceChildren(),result);
    actions.append(result);
    button(controls,ui.vListen,async()=>{
      const r=await call('preview',{...await data(),text:text.value});
      player(audio,r);result.textContent=r.ms+' ms';
    },result);
    name.focus();
  }
  window.voicePanel=async key=>{
    const site=key==='satellites',box=$(site?'vSites':'vServices');
    try{
      state=await call('list');
      updateChat();
      if(key==='chat')return;
      box.replaceChildren();
      const top=group(box,'vButtons'),edit=group(box,'vRows'),status=element('output','');
      const open=row=>editor(edit,site,row);
      top.classList.add('settingsActions');
      button(top,'+ '+(site?ui.vSite:ui.vService),()=>open(),status).classList.add('addEntry');
      inlineHelp(top,site?ui.vSatHelp:ui.vHelp);
      top.after(status);
      const rows=state.items.filter(x=>(x.role==='satellite')===site);
      if(!rows.length)edit.before(element('p',site?ui.vEmptySite:ui.vEmptyService,'scope'));
      search(box,site,open);
      if(!site&&rows.length){
        box.append(element('h4',ui.vDefaults));
        const defaults=group(box);
        for(const role of ['stt','tts','fallback']){
          const opts=state.items.filter(x=>x.role===(role==='fallback'?'tts':role));
          const pick=field(defaults,ui['v'+role],state.defaults[role]||'',[['',ui.vNone],...opts.map(x=>[x.id,x.name])]);
          pick.onchange=async()=>{
            try{state=await call('default',{role,id:pick.value});updateChat();status.textContent=ui.vSave+' ✓'}
            catch(e){pick.value=state.defaults[role]||'';msg(status,e)}
          };
        }
      }
      for(const row of rows){
        const out=element('output','','connectionResult');
        const card=settingsCard(row.name,[ui['v'+row.role],row.serial?[ui.vBridge,row.piper?.voice].filter(Boolean).join(' · '):row.url||ui.vBrowser,row.room,row.voice,row.lang].filter(Boolean).join(' · '),row.enabled===false?'off':'pending',row.enabled===false?ui.vOff:ui.vUnknown);
        card.classList.add('vCard');box.append(card);
        const bar=group(card,'connectionActions');
        if(row.url)button(bar,ui.vCheck,async()=>{
          card.indicate('pending',ui.mChecking);
          try{
            const r=await call('probe',row);
            if(!r.specs[row.role])throw Error(ui.vInvalid);
            card.indicate('ready',ui.vReady);
            out.textContent=ui.vReady+' · '+r.ms+' ms';
          }catch(e){card.indicate('error');throw e}
        },out);
        button(bar,ui.vEdit,()=>open(row),out);
        if(row.serial){
          if(row.enabled&&row.status==='vOffline')card.indicate('error');
          out.textContent=row.enabled?(row.status==='vOffline'?ui.vOffline:row.seen?ui.vSeen+' · '+new Date(row.seen*1000).toLocaleString():ui.vUnknown):ui.vOff;
          if(row.enabled)button(bar,'Piper',async()=>{
            const spec=await call('piperList',{id:row.id});
            const area=group(card,'vRows'),fields=group(area);
            const choice=field(fields,ui.vModel,row.piper?.voice||spec.default,
              Object.entries(spec.voices).map(([v,code])=>[v,v+' · '+code]));
            const params={};
            for(const [k,[min,max,step,def]] of Object.entries(spec.params)){
              const n=params[k]=field(fields,k==='speed'?ui.vSpeed:ui.vPause,row.piper?.[k]??def);
              Object.assign(n,{type:'number',min,max,step});
            }
            const values=()=>({voice:choice.value,lang:spec.voices[choice.value],
              ...Object.fromEntries(Object.entries(params).map(([k,n])=>[k,n.valueAsNumber]))});
            const text=field(area,ui.vAudio,ui.vSample),actions=group(area,'vButtons');
            const audio=element('audio','');audio.controls=true;audio.hidden=true;area.append(audio);
            button(actions,ui.vListen,async()=>{
              const r=await call('piperPreview',{id:row.id,profile:values(),text:text.value});
              player(audio,r);out.textContent=r.ms+' ms';
            },out);
            for(const reset of [false,true])button(actions,reset?ui.vDefaults:ui.vSave,async()=>{
              await call('piperSave',{id:row.id,profile:reset?null:values()});
              await window.voicePanel(key);
            },out);
            button(actions,ui.vStop,()=>area.remove(),out);
          },out);
          button(bar,ui.vLogs,async()=>{
            const logs=await call('bridgeLogs',{id:row.id});
            out.replaceChildren();
            if(!logs.items.length)out.textContent=ui.vNoResults;
            for(const r of logs.items){
              const d=element('details','');
              d.append(element('summary',new Date(r.received).toLocaleString()+' · '+r.question),element('p',r.answer),
                element('small',[r.route,r.switchProof,r.speech?.engine,r.speech?.voice,r.speech?.fallback?ui.vFallback:'',
                  ...['stt','core','tts','ready'].map(k=>k+' '+(r.times[k]??'—')+' ms')].filter(Boolean).join(' · ')));
              out.append(d);
            }
          },out);
        }
        if(site&&row.enabled&&!row.serial){
          button(bar,ui.vMic,b=>microphone(b,out,row,true),out);
          const sound=element('audio','');sound.hidden=true;sound.controls=true;card.append(sound);
          button(bar,ui.vListen,async()=>{
            const r=await call('speaker',{id:row.id,text:ui.vSample});player(sound,r,row.volume);
            out.textContent=r.ms+' ms';
          },out);
        }
        button(bar,ui.vRemove,async()=>{
          if(confirm(ui.vConfirm)){await call('remove',{id:row.id});await window.voicePanel(key)}
        },out).dataset.action='remove';
        card.append(out);
      }
      const logs=group(box,'vRows');
      button(top,ui.vLogs,async()=>{
        const result=await call('logs');
        logs.replaceChildren();
        if(!result.items.length)logs.textContent=ui.vNoResults;
        for(const r of result.items){
          const line=element('details',''),v=r.voice;
          line.append(element('summary',[new Date(v.received).toLocaleString(),v.name,v.room,r.route].filter(Boolean).join(' · ')),
            element('p',r.question),element('p',r.answer),element('small',[v.recognizer,(v.stt??'—')+' ms',r.route,
            (r.core??'—')+' ms',v.engine,v.speaker,(v.tts??'—')+' ms',v.fallback?ui.vFallback:'',r.proof].filter(Boolean).join(' · ')));
          logs.append(line);
        }
      },status);
    }catch(e){if(key!=='chat')msg(box,e)}
  };
})();
