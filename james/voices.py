"""Installation-wide profiles. Conversations and audio receipts stay in the user's store."""
import base64
import concurrent.futures
import json
import os
import secrets
import threading
import time
from . import voice_io as io, connection_tls, speech
from .model_registry import targets, routes


def elapsed(start):
    return round((time.monotonic()-start)*1000)


def error(exc):
    if str(exc)=='vUnavailable':
        return 'vUnavailable'
    return connection_tls.diagnosis(exc) or (
        'vAccess' if isinstance(exc,PermissionError) else
        'vOffline' if isinstance(exc,OSError) else 'vInvalid')


def inspect(url,upload,old=None):
    url=io.address(url)
    tls=connection_tls.binding((old or {}).get('tls'),url,upload)
    if not url.startswith('https:') and any(tls[k] for k in ('ca','cert','key')):
        raise ValueError()
    item=dict(url=url,tls=tls)
    return item,io.probe(item)


def selected(d,old=None):
    item,specs=inspect(d['url'],d.get('tls',{}),old)
    spec=specs[d['role']]
    if d['role']=='satellite':
        return item
    voice=d['voice']
    params=spec['params']
    if not set(params)<={'speed','steps','silence','sentence_silence','silence_duration'}:
        raise ValueError()
    profile=speech.validated(dict(d['params'],engine=spec['engine'],voice=voice,lang=d['lang']),
        dict(voices={voice:None},languages=spec['models'][voice],params=params))
    return dict(item,spec=spec,voice=voice,lang=d['lang'],params={k:profile[k] for k in params})


class Voices:
    def __init__(self,path,rooms):
        self.path,self.rooms=path,rooms
        self.lock=threading.RLock()
        self.cfg=json.loads(path.read_text('utf8')) if path.exists() else dict(items={},defaults={})
        self.searches={}
        self.bridge=None

    def public(self,admin):
        with self.lock:
            rows=[]
            for key,row in self.cfg['items'].items():
                if admin:
                    item={k:v for k,v in row.items() if k not in ("tls","peer")}
                    if row.get('serial'):
                        item['seen']=self.bridge.seen.get(key)
                        item['status']=self.bridge.status
                    item.update(ca=bool(row.get('tls',{}).get('ca')),client=bool(row.get('tls',{}).get('cert')))
                elif row['role']=='satellite' and row['enabled'] and not row['url'] and not row.get('serial'):
                    item={k:row[k] for k in ('role','name','room','enabled','volume')}
                else:
                    continue
                rows.append(dict(item,id=key))
            from .voice_bridge import accounts_allowed
            return dict(accounts=accounts_allowed() if admin and self.bridge else {},items=rows,defaults=self.cfg['defaults'],rooms=self.rooms() if admin else [],
                        networks=list(routes()) if admin else [])

    def save(self,d):
        with self.lock:
            base=self.cfg
            items=base['items'].copy()
            defaults=base['defaults'].copy()
            key=d.get('id')
            old=items[key] if key else {}
        if d['action']=='remove':
            del items[key]
            defaults={k:v for k,v in defaults.items() if v!=key}
        elif d['action']=='save':
            role=d['role']
            name=d['name'].strip()
            if role not in ('stt','tts','satellite') or old.get('role',role)!=role or not name:
                raise ValueError()
            key=key or secrets.token_hex(16)
            if role=='satellite':
                if d['room'] and d['room'] not in self.rooms():
                    raise ValueError()
                if old and bool(old.get('serial'))!=bool(d.get('serial')):
                    raise ValueError()
                if d.get('serial'):
                    from .voice_bridge import pin, accounts_allowed
                    peer=d.get('peer') or old.get('peer')
                    pin(peer)
                    if int(d['uid']) not in accounts_allowed() or not 1024<=int(d['port'])<=65535:
                        raise ValueError()
                    item=dict(serial=d['serial'].strip(),peer=peer,port=int(d['port']),uid=int(d['uid']),url='')
                    if old.get('piper') and peer==old.get('peer'):
                        item['piper']=old['piper']
                    if not item['serial'] or old and old['serial']!=item['serial']:
                        raise ValueError()
                elif d['url'] and d['enabled'] is not True:
                    item={'url':io.address(d['url'])}
                else:
                    item=selected(d,old) if d['url'] else {'url':''}
                if not 0<=d['volume']<=1:
                    raise ValueError()
                item.update(enabled=d['enabled'] is True,room=d['room'],volume=d['volume'])
            else:
                item=selected(d,old)
            items[key]=dict(item,name=name,role=role)
        elif d['action']=='piperSave':
            profile=d.get('profile')
            if profile:
                profile=self.piper(old,profile)[1]
            items[key]=dict(old,piper=profile)
        elif d['action']=='default':
            role=d['role']
            if role not in ('stt','tts','fallback'):
                raise ValueError()
            if key and old['role']!=('tts' if role=='fallback' else role):
                raise ValueError()
            defaults[role]=key
        else:
            raise ValueError()
        with self.lock:
            if base is not self.cfg:
                raise ValueError()
            cfg=dict(items=items,defaults=defaults)
            tmp=self.path.with_suffix('.tmp')
            with os.fdopen(os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600),'w',encoding='utf8') as f:
                json.dump(cfg,f)
            try:
                if self.bridge:
                    self.bridge.apply(items)
                tmp.replace(self.path)
            except Exception:
                tmp.unlink(missing_ok=True)
                if self.bridge:
                    self.bridge.apply(base['items'])
                raise
            self.cfg=cfg
            if self.bridge and (base['defaults']!=defaults or
                    base['items'].get(defaults.get('tts'))!=items.get(defaults.get('tts')) or
                    not any(r.get('serial') and r.get('enabled') for r in base['items'].values())):
                self.bridge.warm()
        return self.public(True)

    def room_edit(self,inventory,request):
        """Move configured satellites with their room, without restarting audio."""
        old=request['edit']['from']
        new=request['edit']['to'].strip()
        with self.lock:
            updates={key:dict(r,room=new) for key,r in self.cfg['items'].items()
                     if old and r['role']=='satellite' and r['room']==old}
            if not updates:
                return inventory.manage(request)
            cfg=dict(self.cfg,items={**self.cfg['items'],**updates})
            tmp=self.path.with_suffix('.tmp')
            try:
                with os.fdopen(os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600),'w',encoding='utf8') as f:
                    json.dump(cfg,f)
                rev,rows=inventory.current()
                before=inventory.metadata()
                result=inventory.manage(request)
                try:
                    tmp.replace(self.path)
                except OSError:
                    inventory._save(rev+1,rows,before)
                    raise
                self.cfg=cfg
                return result
            finally:
                tmp.unlink(missing_ok=True)

    def piper(self,row,profile=None):
        from .voice_bridge import pin
        queue=self.bridge.previews.get(pin(row['peer']))
        catalog=queue.online() if queue and row.get('enabled') else None
        if not catalog:
            raise ValueError('vUnavailable')
        if not profile:
            return queue,catalog
        return queue,speech.validated(dict(profile,engine='piper'),catalog)

    def satellite(self,key,admin,bridge=False):
        row=self.cfg['items'][key]
        if bool(row.get('serial'))!=bridge:
            raise PermissionError()
        if row['role']!='satellite' or not row['enabled'] or (row['url'] and not admin):
            raise PermissionError()
        if row['room'] and row['room'] not in self.rooms():
            raise ValueError()
        return row

    def assign(self,store,key,admin,bridge=False):
        row=self.satellite(key,admin,bridge)
        with self.lock:
            store.save_satellite(key,row['name'],row['room'],not store.satellite(key))
            return store.satellite(key)

    def default(self,role):
        cfg=self.cfg
        if not cfg['defaults'].get(role):
            raise ValueError('vUnavailable')
        return cfg['items'][cfg['defaults'][role]]

    def discover(self,d,uid):
        # Only the selected protocol, explicit private scope, no TLS credentials.
        hosts=targets(d['scope'])
        port=int(d['port'])
        scheme=d['scheme']
        if not 1<=port<=65535 or scheme not in ('wyoming','https'):
            raise ValueError()
        with self.lock:
            if uid in self.searches and not self.searches[uid].get('end'):
                raise ValueError()
            self.searches[uid]=job=dict(cancel=threading.Event(),found=[],total=len(hosts),done=0)
        def one(host):
            if job['cancel'].is_set():
                return
            url=f'{scheme}://{host}:{port}'
            try:
                specs=io.probe(dict(url=url,tls={}),1.2)
                result=dict(url=url,roles=list(specs))
            except Exception as exc:
                if error(exc) not in ('vTrust','vClient','vHost'):
                    return
                result=dict(url=url,roles=[],problem=error(exc))
            finally:
                with self.lock:
                    job['done']+=1
            with self.lock:
                job['found'].append(result)
        def run():
            with concurrent.futures.ThreadPoolExecutor(8) as pool:
                list(pool.map(one,hosts))
            with self.lock:
                job['end']=True
        threading.Thread(target=run,daemon=True).start()

    def manage(self,d,uid,admin,store):
        action=d['action']
        start=time.monotonic()
        if action=='list':
            return self.public(admin)
        if action=='logs':
            items=[]
            with store.db() as db:
                for r in db.execute("SELECT question,answer,stats FROM turns WHERE stats LIKE '%\"voice\"%' ORDER BY seq DESC"):
                    stats=json.loads(r[2])
                    if stats.get('voice'):
                        items.append(dict(voice=stats['voice'],question=r[0],answer=r[1],route=stats.get('route'),
                                          core=stats.get('total_ms'),proof=stats.get('switch_proof')))
            return dict(items=items)
        if action=='recognize':
            sat=self.satellite(d['id'],admin)
            pcm=io.capture(sat) if sat['url'] else base64.b64decode(d['pcm'],validate=True)
            if not 0<len(pcm)<=960000 or len(pcm)%2:
                raise ValueError()
            service=self.default('stt')
            start=time.monotonic()
            return dict(text=io.transcribe(service,pcm),ms=elapsed(start),model=service['voice'])
        if action=='speak':
            sat=self.satellite(d['id'],admin)
            with store.db() as db:
                row=db.execute('SELECT answer,stats FROM turns WHERE id=? AND state IN (\'done\',\'limited\')',(d['turn'],)).fetchone()
            if not row:
                raise ValueError()
            stats=json.loads(row[1])
            voice=stats['voice']
            if voice['source']!=d['id']:
                raise PermissionError()
            text=row[0].strip()
            service=self.default('tts')
            fallback=False
            try:
                raw=io.render(service,text)
            except Exception:
                other=self.default('fallback')
                if other==service:
                    raise
                service=other
                fallback=True
                raw=io.render(service,text)
            voice.update(tts=elapsed(start),engine=service['name'],speaker=service['voice'],fallback=fallback)
            with store.db() as db:
                db.execute('UPDATE turns SET stats=? WHERE id=?',(json.dumps(stats),d['turn']))
            return output(raw,sat,voice['tts'],fallback)
        if not admin:
            raise PermissionError()
        if action=='piperList':
            return self.piper(self.cfg['items'][d['id']])[1]
        if action=='piperPreview':
            queue,profile=self.piper(self.cfg['items'][d['id']],d['profile'])
            return output(queue.render(profile,d['text']),{},elapsed(start))
        if action=='bridgeLogs':
            row=self.cfg['items'][d['id']]
            if not row.get('serial'):
                raise ValueError()
            return dict(items=self.bridge.diagnostics(d['id'],row))
        if action=='search':
            self.discover(d,uid)
            return {}
        if action in ('poll','cancel'):
            with self.lock:
                job=self.searches[uid]
                if action=='cancel':
                    job['cancel'].set()
                if job.get('end') or action=='cancel':
                    del self.searches[uid]
                return dict(done=job['done'],total=job['total'],found=job['found'][:],end=job.get('end',False))
        if action in ('probe','preview'):
            old=self.cfg['items'][d['id']] if d.get('id') else {}
            if action=='probe':
                _,specs=inspect(d['url'],d.get('tls',{}),old)
                return dict(specs=specs,ms=elapsed(start))
            if d['role']!='tts':
                raise ValueError()
            return output(io.render(selected(d,old),d['text']),{},elapsed(start))
        if action=='speaker':
            sat=self.satellite(d['id'],admin)
            return output(io.render(self.default('tts'),d['text']),sat,elapsed(start))
        return self.save(d)


def output(raw,sat,ms,fallback=False):
    if sat.get('url'):
        io.play(sat,raw)
    return dict(wav='' if sat.get('url') else base64.b64encode(raw).decode(),ms=ms,fallback=fallback)
