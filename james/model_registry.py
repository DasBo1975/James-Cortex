"""Local chat profiles. Discovery and catalogue requests never start inference."""
import math
import hashlib
import http.client
import ipaddress
import json
import os
import re
import secrets
import ssl
import subprocess
import threading
import time
from urllib.parse import urlsplit
from .inference import Job, stream
from .model_transport import LocalTarget, LINK, release

PRIVATE=tuple(map(ipaddress.ip_network,('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')))


class Problem(ValueError):
    pass


def routes():
    try:
        raw=json.loads(subprocess.check_output(['ip','-j','-4','route','show','scope','link'],timeout=2))
        return {r['dst']:r['dev'] for r in raw if '/' in r.get('dst','')
                and any(ipaddress.ip_network(r['dst']).subnet_of(n) for n in PRIVATE)}
    except (OSError,ValueError,KeyError,subprocess.SubprocessError):
        return {}


TYPICAL=(8080,11434,1234,8000,443,8443)


def targets(value):
    """Expand only the explicitly selected private IPv4 scope."""
    result=set()
    try:
        for part in re.split(r'[,;\s]+',value.strip()):
            if '-' in part:
                start,end=map(ipaddress.IPv4Address,part.split('-'))
                if not 0<=int(end)-int(start)<256:
                    raise Problem('mScope')
                items=(ipaddress.IPv4Address(n) for n in range(int(start),int(end)+1))
            else:
                net=ipaddress.IPv4Network(part,strict=True)
                if net.num_addresses>256:
                    raise Problem('mScope')
                items=net.hosts()
            for ip in items:
                if not any(ip in n for n in PRIVATE):
                    raise Problem('mScope')
                result.add(str(ip))
                if len(result)>256:
                    raise Problem('mScope')
    except (ValueError,AttributeError):
        raise Problem('mScope') from None
    if not result:
        raise Problem('mScope')
    return sorted(result,key=ipaddress.IPv4Address)


def search_ports(d):
    ports=list(TYPICAL) if d.get('typical') is True else []
    for field in re.split(r'[,;\s]+',d.get('ports','').strip()):
        if not field:
            continue
        if not re.fullmatch('[0-9]{1,5}',field) or not 1<=int(field)<=65535:
            raise Problem('mPorts')
        if int(field) not in ports:
            ports.append(int(field))
    if not 1<=len(ports)<=10:
        raise Problem('mPorts')
    return ports


def parse_models(raw,path,strict=True):
    """Only trust model-specific response fields. Never infer a provider from a port."""
    if not isinstance(raw,dict):
        return
    if path=='/api/v1/model':
        name=raw.get('result')
        if isinstance(name,str) and name.isprintable() and name.lower().startswith('koboldcpp/') and name!='koboldcpp/protected-model':
            return 'mKobold',{name:'listed'}
        return
    standard=path=='/v1/models'
    rows=raw.get('data' if standard else 'models')
    if not isinstance(rows,list):
        return
    if not rows:
        if standard and raw.get('object')=='list':
            return 'mCompatible',{}
        return
    result={}
    owners=set()
    for item in rows:
        if not isinstance(item,dict):
            return
        if standard:
            name=item.get('id')
            owner=str(item.get('owned_by','')).lower()
            if strict and item.get('object')!='model' and not (raw.get('object')=='list' and owner):
                return
            owners.add(owner)
            status=item.get('status')
            state=status.get('value') if isinstance(status,dict) else status
        elif path=='/api/tags':
            name=item.get('name')
            if not (item.get('digest') and isinstance(item.get('details'),dict)):
                return
            state=None
        else:
            name=item.get('key')
            instances=item.get('loaded_instances')
            if not isinstance(instances,list) or not item.get('display_name') or not item.get('type'):
                return
            state='loaded' if instances else 'unloaded'
        if not isinstance(name,str) or not name.strip() or not name.isprintable():
            return
        result[name]=state if state in ('loaded','unloaded','loading','failed') else 'listed'
    if not standard:
        return ('mOllamaType' if path=='/api/tags' else 'mLMStudio'),result
    provider='mCompatible'
    if owners and owners.issubset({'llamacpp','llama.cpp'}):
        provider='mLlama'
    return provider,result


def identify(ip,port,scheme,stopped):
    """Anonymous metadata only. An HTTP response or TLS certificate alone proves no model capability."""
    protocols=('https','http') if scheme=='both' else (scheme,)
    for protocol in protocols:
        address=f'{protocol}://{ip}:{port}'
        fallback=None
        for path in CATALOGUES.values():
            if path=='/api/v1/model' and fallback and fallback['group']=='confirmed':
                return fallback
            if stopped():
                return
            conn=LocalTarget(address).connect(.8)
            try:
                conn.request('GET',path,headers={'Accept':'application/json','Connection':'close'})
                with conn.getresponse() as r:
                    if r.status in (401,403):
                        if not fallback or fallback['group']!='confirmed':
                            return dict(address=address,group='protected',state='mPossible' if r.status==401 else 'mForbidden',path=path)
                        continue
                    if fallback is None:
                        fallback=dict(address=address,group='other',state='mOtherService',path='')
                    if r.status!=200:
                        if r.status in (404,405):
                            continue
                        return fallback
                    raw=json.loads(r.read(512*1024+1))
                    if path=='/api/v1/model' and isinstance(raw,dict) and raw.get('result')=='koboldcpp/protected-model':
                        return dict(address=address,group='protected',provider='mKobold',state='mPossible',path=path)
                    parsed=parse_models(raw,path)
                    if parsed is None:
                        continue
                    provider,models=parsed
                    if fallback['group']=='confirmed':
                        if not set(models).intersection(fallback['models']):
                            continue
                        # Preserve the actual chat IDs and enrich matching status only.
                        fallback['provider']=provider
                        for key in fallback['models']:
                            if models.get(key,'listed')!='listed':
                                fallback['models'][key]=models[key]
                        return fallback
                    fallback=dict(address=address,group='confirmed',provider=provider,models=models,
                                  state='mCatalog' if models else 'mEmpty',path=path)
                    if provider!='mCompatible':
                        return fallback
            except ssl.SSLCertVerificationError:
                return fallback or dict(address=address,group='other',state='mUntrusted',path='')
            except ssl.SSLError as exc:
                if not fallback and getattr(exc,'reason','') in ('WRONG_VERSION_NUMBER','UNEXPECTED_EOF_WHILE_READING','HTTP_REQUEST') and scheme=='both':
                    break
                return fallback
            except (TimeoutError,ConnectionResetError,http.client.RemoteDisconnected):
                if not fallback and protocol=='https' and scheme=='both' and not isinstance(conn.sock,ssl.SSLSocket):
                    break
                return fallback
            except (ValueError,RecursionError):
                continue
            except (OSError,http.client.HTTPException):
                return fallback
            finally:
                conn.close()
        else:
            return fallback


class Search:
    """One bounded, administrator-owned search. Stop when the UI stops polling."""
    def __init__(self,d,uid,own=None):
        self.scheme=d['scheme']
        if self.scheme not in ('http','https','both'):
            raise Problem('mNetwork')
        ips,ports=targets(d['network']),search_ports(d)
        tasks=[(ip,port) for ip in ips for port in ports if (ip,port)!=own]
        self.total=len(tasks)
        self.tasks=iter(tasks)
        self.uid=uid
        self.id=secrets.token_hex(16)
        self.lock=threading.Lock()
        self.done=0
        self.hits=[]
        self.state='running' if self.total else 'complete'
        self.last=time.monotonic()
        self.until=self.last+360
        self.workers=min(12,self.total)

    def start(self):
        for _ in range(self.workers):
            threading.Thread(target=self.worker,daemon=True).start()

    def stopped(self):
        now=time.monotonic()
        return self.state!='running' or now>=self.until or now-self.last>12

    def worker(self):
        try:
            while True:
                with self.lock:
                    if self.stopped():
                        return
                    item=next(self.tasks,None)
                if item is None:
                    return
                result=identify(*item,self.scheme,self.stopped)
                with self.lock:
                    if self.stopped():
                        return
                    if result:
                        self.hits.append(result)
                    self.done+=1
        finally:
            with self.lock:
                self.workers-=1
                if not self.workers and self.state=='running':
                    self.state='complete' if self.done==self.total else 'partial'

    def report(self,cancel=False):
        with self.lock:
            if self.state=='running':
                if cancel:
                    self.state='cancelled'
                elif self.stopped():
                    self.state='partial'
            self.last=time.monotonic()
            return dict(search=self.id,state=self.state,total=self.total,done=self.done,hits=list(self.hits))


def address(raw):
    if LINK and raw==LINK:
        return LINK
    u=urlsplit(raw.strip())
    if (u.scheme not in ('http','https') or not u.hostname or not re.fullmatch(r'[A-Za-z0-9._-]+',u.hostname)
        or u.username is not None or u.query or u.fragment or u.path.rstrip('/') not in ('','/v1') or u.port==0):
        raise Problem('mAddress')
    return f"{u.scheme}://{u.hostname}:{u.port or (443 if u.scheme=='https' else 80)}"


# Catalogue paths are independent of the chat wire format.
CATALOGUES={'openai':'/v1/models','ollama':'/api/tags','lmstudio':'/api/v1/models','kobold':'/api/v1/model'}


def catalog(server,timeout=4,details=False):
    mode=server.get('api','auto')
    if mode=='manual':
        result={server['manual']:'listed'}
        return ('mManual',result) if details else result
    if mode!='auto' and mode not in CATALOGUES:
        raise Problem('mInvalid')
    target=LocalTarget(server['address'])
    headers={'Accept':'application/json'}
    if server['key']:
        headers['Authorization']='Bearer '+server['key']
    for kind in (CATALOGUES if mode=='auto' else (mode,)):
        path=CATALOGUES[kind]
        conn=target.connect(timeout)
        try:
            conn.request('GET',path,headers=headers)
            with conn.getresponse() as r:
                if r.status in (401,403):
                    raise Problem('mAuth')
                if r.status in (404,405):
                    continue
                if r.status!=200:
                    raise Problem('mPath')
                try:
                    raw=json.loads(r.read(2097153))
                except (ValueError,RecursionError):
                    continue
                if not isinstance(raw,dict):
                    continue
                if raw.get('result')=='koboldcpp/protected-model':
                    raise Problem('mAuth')
                if raw.get('data' if kind=='openai' else 'models')==[]:
                    raise Problem('mEmpty')
                parsed=parse_models(raw,path,strict=False)
                if not parsed:
                    continue
                provider,result=parsed
                if server['key'] and any(server['key'] in name for name in result):
                    raise Problem('mPath')
                server['api']=kind
                server['provider']=provider
                return parsed if details else result
        finally:
            release(conn)
    raise Problem('mPath')


def endpoint(server,profile=None):
    target=LocalTarget(server['address'],server.get('api','openai'),server.get('provider')=='mLlama')
    target.options=checked_options(server,profile or {}).copy()
    target.managed='_access' in server
    target.source_grants=server.get('_access',{}).get('source_grants',{})
    target.read_tools=target.options.pop('read_tools',False)
    target.timeout=(profile or {}).get('timeout',180)
    return target


def trial(server,model,limit=32,profile=None):
    start=time.monotonic()
    stats={}
    payload=dict(model=model,stream=True,max_tokens=min(32,limit),
                 messages=[dict(role='user',content='Reply with OK.')])
    try:
        reply=''.join(stream(endpoint(server,profile),server['key'],payload,Job('probe'),stats))
    except (ValueError,OSError,http.client.HTTPException):
        raise Problem('mAuth' if stats.get('http') in (401,403) else 'mNoReply') from None
    if not reply.strip() or stats.get('finish')!='stop':
        raise Problem('mNoReply')
    return dict(ms=round(1000*(time.monotonic()-start)),tested=True)


# Only the server-side protocol decision can unlock optional request fields.
RANGES={'temperature':(0,2),'top_p':(0,1),'top_k':(0,None),'min_p':(0,1),
        'repeat_penalty':(0,None),'presence_penalty':(-2,2),'frequency_penalty':(-2,2)}

def options_for(server):
    candidates=protocol_options(server)
    policy=server.get('_access')
    if policy is None:
        return candidates
    return [k for k in candidates if k in policy.get('allowed',[])]

def access_info(server):
    policy=server.get('_access')
    if policy is None:
        return None
    samples={}
    for model,fields in policy.get('defaults',{}).items():
        samples[model]={k:v for k,v in fields.items() if k in RANGES and type(v) in (float,int) and math.isfinite(v)}
    return dict(observed=policy.get('observed',''),defaults=samples,
                unavailable=[k for k in protocol_options(server) if k not in options_for(server)])

def protocol_options(server):
    if server.get('api')=='ollama':
        return ['temperature','top_p','top_k','repeat_penalty']
    if server.get('provider')=='mLlama':
        return [*RANGES,'cache_prompt','usage','read_tools']
    if server.get('api') in ('openai','manual','lmstudio','kobold'):
        return ['temperature','top_p']+(['read_tools'] if server.get('api')!='kobold' else [])
    return []

def checked_options(server,raw):
    values=raw.get('options',{})
    allowed=options_for(server)
    if not isinstance(values,dict) or any(k not in allowed for k in values):
        raise Problem('mBadOptions')
    for k,v in values.items():
        if k in ('cache_prompt','usage','read_tools'):
            valid=type(v) is bool
        else:
            lo,hi=RANGES[k]
            valid=(type(v) in (float,int) and math.isfinite(v) and lo<=v and
                   (hi is None or v<=hi) and (k!='top_k' or type(v) is int))
        if not valid:
            raise Problem('mBadOptions')
    return values

def profile(server,raw):
    name=raw['upstream']
    label=raw['label'].strip()
    context=int(raw['context'])
    limit=int(raw['max_output'])
    if not label or not label.isprintable() or not 16<=limit<context:
        raise Problem('mBudget')
    ident=hashlib.sha256(json.dumps([server['id'],server['address'],name]).encode()).hexdigest()[:32]
    initial=int(raw.get('initial',min(512,limit)))
    timeout=int(raw.get('timeout',180))
    if not 16<=initial<=limit or not 1<=timeout<=2147483:
        raise Problem('mBadOptions')
    return dict(id=ident,upstream=name,label=label,context=context,max_output=limit,
                initial=initial,timeout=timeout,options=checked_options(server,raw))


class Registry:
    def __init__(self,path,own=None):
        self.own=own
        self.path=path
        self.lock=threading.Lock()
        self.pending={}
        self.search=None
        access_path=path.with_name('model-access.json')
        self.access=json.loads(access_path.read_text(encoding='utf8')) if access_path.exists() else {}
        self.config=json.loads(path.read_text(encoding='utf8')) if path.exists() else dict(revision=0,servers=[],default='')

        for s in self.config['servers']:
            self.attach(s)
            if '_access' in s:
                for model in s['models']:
                    model['options']={k:v for k,v in model.get('options',{}).items() if k in options_for(s)}

    def attach(self,s):
        s.pop('_access',None)
        if s['address'] in self.access:
            s['_access']=self.access[s['address']]

    @property
    def profiles(self):
        return {p['id']:dict(p,label=s['name']+' · '+p['label'],endpoint=endpoint(s,p),key=s['key'])
                for s in self.config['servers'] for p in s['models']}

    def public(self):
        c=self.config
        return dict(revision=c['revision'],default=c['default'],networks=list(routes()),typical=list(TYPICAL),
                    servers=[dict(id=s['id'],address=s['address'],name=s['name'],auth=bool(s['key']),
                                  access=access_info(s),options=options_for(s),api=s.get('api','auto'),provider=s.get('provider',''),manual=s.get('manual',''),models=s['models']) for s in c['servers']])

    def persist(self,servers,default):
        if default and not any(default==m['id'] for s in servers for m in s['models']):
            raise Problem('mStale')
        cfg=dict(servers=servers,default=default,revision=self.config['revision']+1)
        tmp=self.path.with_suffix('.tmp')
        with os.fdopen(os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600),'w',encoding='utf8') as f:
            stored=[{k:v for k,v in s.items() if k!='_access'} for s in servers]
            json.dump(dict(cfg,servers=stored),f)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(self.path)
        self.config=cfg
        self.pending.clear()
        return self.public()

    def run(self,d,uid):
        try:
            return self.process(d,uid)
        except Problem as exc:
            return dict(problem=str(exc))
        except ssl.SSLError:
            return dict(problem='mTLS')
        except PermissionError:
            return dict(problem='mLocal')
        except (OSError,http.client.HTTPException,subprocess.SubprocessError):
            return dict(problem='mOffline')
        except (TypeError,KeyError,AttributeError,ValueError,OverflowError):
            return dict(problem='mInvalid')

    def process(self,d,uid):
        op=d['action']
        if op=='view':
            return self.public()
        if op in ('discover','progress','cancel'):
            with self.lock:
                if op=='discover':
                    if self.search and self.search.workers:
                        raise Problem('mBusy')
                    self.search=Search(d,uid,self.own)
                    self.search.start()
                elif not self.search or self.search.uid!=uid or self.search.id!=d.get('search'):
                    raise Problem('mStale')
                return self.search.report(op=='cancel')
        c=self.config
        servers=c['servers']
        old=next((s for s in servers if s['id']==d.get('id')),None)
        if d.get('revision')!=c['revision'] or d.get('id') and not old:
            raise Problem('mStale')
        if op=='probe':
            url=address(d['address'])
            if url.startswith('http:') and d.get('acceptHttp') is not True:
                raise Problem('mHttp')
            key=''
            if d.get('auth') is True:
                if url.startswith('http:') and not url.startswith(('http://127.0.0.1:','http://localhost:')):
                    raise Problem('mSecure')
                key=d.get('key','').strip() or (old['key'] if old and old['address']==url else '')
                if not re.fullmatch('[!-~]+',key):
                    raise Problem('mKey')
            server=dict(id=old['id'] if old else secrets.token_hex(16),address=url,key=key)
            self.attach(server)
            server['api']=d.get('api','auto')
            if server['api']=='manual':
                name=d.get('manual','').strip()
                if not name or not name.isprintable() or (key and key in name) or d.get('confirm') is not True:
                    raise Problem('mManualRequired')
                server['manual']=name
                trial(server,name)
            provider,choices=catalog(server,details=True)
            token=secrets.token_urlsafe(24)
            with self.lock:
                if c is not self.config:
                    raise Problem('mStale')
                self.pending[uid]=(token,server,choices,time.monotonic())
            return dict(ticket=token,choices=choices,provider=provider,api=server['api'],options=options_for(server),access=access_info(server))
        if op=='check' and old:
            if old.get('api')=='manual':
                raise Problem('mManualOnly')
            provider,states=catalog(dict(old),details=True)
            return dict(provider=provider,choices=states,states=[states.get(m['upstream'],'absent') for m in old['models']],count=len(states))
        if op=='test' and old:
            model=next((p for p in old['models'] if p['id']==d['model']),None)
            if not model or d.get('confirm') is not True:
                raise Problem('mStale')
            state=catalog(dict(old)).get(model['upstream'])
            if state not in ('loaded','listed'):
                raise Problem('mNotLoaded')
            return trial(old,model['upstream'],model['max_output'],model)
        with self.lock:
            if c is not self.config:
                raise Problem('mStale')
            if op=='tune' and old:
                current=next((m for m in old['models'] if m['id']==d.get('model')),None)
                if not current:
                    raise Problem('mStale')
                item=profile(old,dict(d['profile'],upstream=current['upstream'],label=current['label']))
                updated=dict(old,models=[item if m is current else m for m in old['models']])
                return self.persist([updated if s is old else s for s in servers],c['default'])
            if op=='default':
                return self.persist(servers,d['model'])
            others=[s for s in servers if s is not old]
            if op=='save':
                if uid not in self.pending:
                    raise Problem('mStale')
                token,server,choices,at=self.pending[uid]
                if d.get('ticket')!=token or time.monotonic()-at>600 or (old and old['id']!=server['id']):
                    raise Problem('mStale')
                if any(s['address']==server['address'] or s['id']==server['id'] for s in others):
                    raise Problem('mDuplicate')
                name=d['name'].strip()
                if not name or not name.isprintable():
                    raise Problem('mName')
                models=[profile(server,m) for m in d['models']]
                if len({m['id'] for m in models})!=len(models) or any(m['upstream'] not in choices for m in models):
                    raise Problem('mStale')
                others.append(dict(server,name=name,models=models))
            elif op!='remove' or not old:
                raise Problem('mInvalid')
            default=c['default'] if any(m['id']==c['default'] for s in others for m in s['models']) else ''
            return self.persist(others,default)
