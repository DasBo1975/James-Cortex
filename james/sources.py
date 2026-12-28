"""An operator-selected MCP catalogue. No installation bindings or write capability."""
from urllib.parse import urlsplit
import hashlib, http.client, json, os, re, secrets, ssl, threading, time
from . import accounts, context, reads
from .selection import actor, SatelliteAccess
from .hub import Hub, Denied, Unclear, Failed
from .inference import Job
from .model_transport import LocalTarget

ERRORS=(Denied,Unclear,Failed,OSError,ValueError,TypeError,KeyError,AttributeError,http.client.HTTPException)


def contract(name):
    # Only these two schemas have a special meaning for context preparation.
    return next((k for k in ('house_references','get_states') if name==k or name.endswith('-'+k)),None)


class Reader(Hub):
    def __init__(self,cfg,job):
        u=urlsplit(cfg['url'])
        if (u.scheme!='https' or not u.hostname or u.port==0
                or u.username is not None or u.query or u.fragment or '\\' in cfg['url']
                or any(c.isspace() for c in cfg['url'])):
            raise ValueError()
        self.target=LocalTarget('https://'+u.hostname+':'+str(u.port or 443))
        self.endpoint={'path':u.path or '/'}
        self.ctx=ssl.create_default_context(cadata=cfg['ca'] or None)
        self.headers={'Content-Type':'application/json','Accept':'application/json, text/event-stream'}
        if cfg['token']:
            if not cfg['token'].isascii() or not cfg['token'].isprintable():
                raise ValueError()
            self.headers['Authorization']='Bearer '+cfg['token']
        self.job=job
        self.office=False
        self.timings=[]
        self.deadline=time.monotonic()+22

    def available(self,policy=None):
        names=self.catalog()
        result={}
        for n in sorted(names):
            schema=self.schemas[n]
            if not re.fullmatch(r'[a-zA-Z0-9_.-]+',n) or schema.get('type')!='object' or 'core_offset' in schema.get('properties',{}):
                continue
            stamp=hashlib.sha256(json.dumps(schema,sort_keys=True).encode()).hexdigest()
            if (n in self.readonly if policy is None else policy.get(n)==stamp):
                result[n]=stamp
        return result


class Sources:
    def __init__(self,path):
        self.path=path
        self.lock=threading.RLock()
        data=json.loads(path.read_text(encoding='utf8')) if path.exists() else {}
        # Read the original single connection without rewriting it on startup.
        self.servers=data.get('servers',{'primary':data} if data else {})
        self.pending={}

    @property
    def current(self):
        return next(iter(self.servers.values()),None)

    def catalogue(self,reader,cfg):
        path=self.path.with_name('source-policy.json')
        policy=json.loads(path.read_text(encoding='utf8')).get(cfg['url']) if path.exists() else None
        return reader.available(policy)

    def view(self,key=None):
        def public(k,c):
            return dict(id=k,name=c.get('name') or urlsplit(c.get('url','')).netloc,
                        url=c.get('url',''),kind=c.get('kind','mcp'),total=c.get('total',len(c.get('labels',{})) or None),labels=c.get('labels',{}),tools=list(c.get('tools',{})),
                        authenticated=bool(c.get('token')),customCA=bool(c.get('ca')),
                        shared=c.get('shared',False),revision=c.get('revision',''))
        key=key if key in self.servers else next(iter(self.servers),'')
        return dict(public(key,self.servers.get(key,{})),
                    servers=[public(k,c) for k,c in self.servers.items()])

    def persist(self,key,cfg):
        updated=self.servers.copy()
        if cfg is None:
            del updated[key]
        else:
            updated[key]=cfg
        if updated:
            tmp=self.path.with_suffix('.tmp')
            with os.fdopen(os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600),'w') as f:
                json.dump(dict(servers=updated),f)
                f.flush()
                os.fsync(f.fileno())
            tmp.replace(self.path)
        else:
            self.path.unlink(missing_ok=True)
        self.servers=updated
        self.pending.clear()
        return self.view(key)

    def manage(self,d,uid):
        op=d['action']
        with self.lock:
            key=d.get('id',next(iter(self.servers),''))
            if op=='view':
                return self.view(key)
            if not isinstance(key,str) or key and key not in self.servers:
                raise Denied()
            old=self.servers.get(key,{})
            if d.get('revision')!=old.get('revision',''):
                raise Denied()
            if op=='remove' and old:
                return self.persist(key,None)
            if op=='test':
                cfg=old
            elif op=='probe':
                self.pending.pop(uid,None)
                cfg={k:d.get(k,'').strip() for k in ('url','token','ca','name')}
                cfg['kind']=d.get('kind',old.get('kind','mcp'))
                if cfg['kind'] not in ('hub','mcp'):
                    raise ValueError()
                if 'PRIVATE KEY' in cfg['ca'] or any(c['url']==cfg['url'] for i,c in self.servers.items() if i!=key):
                    raise ValueError()
                if cfg['url']==old.get('url') and not cfg['ca']:
                    cfg['ca']=old['ca']
                if (cfg['url']==old.get('url') and cfg['ca']==old.get('ca')
                        and not cfg['token'] and not d.get('clear')):
                    cfg['token']=old['token']
            elif op=='save':
                if uid not in self.pending:
                    raise Denied()
                owner,ticket,until,cfg,choices,known=self.pending[uid]
                if key!=owner or d['ticket']!=ticket or time.monotonic()>until:
                    raise Denied()
                selected=d['tools']
                if not isinstance(selected,list) or not set(selected)<=choices.keys():
                    raise Denied()
                tools={n:choices[n] for n in selected}
                labels={}
                for n,item in d.get('labels',{}).items():
                    if n not in known:
                        raise Denied()
                    label={field:item.get(field,'').strip() for field in ('title','group')}
                    if any(label.values()):
                        labels[n]=label
                cfg=dict(cfg,tools=tools,total=len(known),labels=labels,shared=d.get('shared') is True,revision=secrets.token_hex(16))
                return self.persist(key or secrets.token_hex(8),cfg)
            else:
                raise ValueError()
        if op=='test':
            return self.test(cfg,uid,d)
        reader=Reader(cfg,Job('probe'))
        choices=self.catalogue(reader,cfg)
        details=[]
        for n in sorted(reader.descriptions):
            schema=reader.schemas.get(n,{})
            origin=reader.origins.get(n,'')
            prefix=n.rpartition('-')[0] if cfg['kind']=='hub' else ''
            details.append(dict(name=n,origin=reads.protect(origin),prefix=prefix,description=reads.protect(str(reader.descriptions[n] or '')),
                enabled=n in choices,saved=cfg['url']==old.get('url') and n in choices
                and old['tools'].get(n)==choices[n],schema=reads.protect(schema) if n in choices else {}))
        with self.lock:
            if self.servers.get(key) is not (old or None) or any(c['url']==cfg['url'] for i,c in self.servers.items() if i!=key):
                raise Denied()
            ticket=secrets.token_hex(16)
            cfg=dict(cfg,origins={t['name']:t['origin'] for t in details if t['origin']})
            self.pending[uid]=key,ticket,time.monotonic()+600,cfg,choices,set(reader.descriptions)
            return dict(choices=list(choices),details=details,ticket=ticket)

    def test(self,cfg,uid,d):
        name=d['tool']
        if not self.permitted(cfg,uid) or name not in cfg['tools']:
            raise Denied()
        job=Job('manual-read')
        start=time.monotonic()
        session=self.connect(cfg,uid,job)
        args=d.get('args',{})
        if not isinstance(args,dict) or 'core_offset' in args:
            raise ValueError()
        _,raw,sig,_=reads.run(session,{name:name},dict(name=name,arguments=reads.compact(args)),job,
                              lambda event:None,{})
        if not sig:
            return dict(problem='srcTestFailed')
        if cfg.get('token') and cfg['token'] in raw:
            raise Denied()
        return dict(result=json.loads(raw),ms=round((time.monotonic()-start)*1000))

    def permitted(self,cfg,uid):
        if not cfg or uid is None or not any(c is cfg for c in self.servers.values()):
            return False
        if isinstance(uid,SatelliteAccess):
            return cfg.get('shared') is True and uid.level() in ('read','control')
        with accounts.db() as db:
            row=db.execute("SELECT admin,devices FROM users WHERE id=? AND status='active'",(uid,)).fetchone()
        return bool(row and (row['admin'] or (cfg['shared'] and row['devices'] in ('read','control'))))

    def connect(self,cfg,uid,job):
        reader=Reader(cfg,job)
        available=self.catalogue(reader,cfg)
        if any(available.get(k)!=v for k,v in cfg['tools'].items()):
            raise Denied()
        if not self.permitted(cfg,uid):
            raise Denied()
        return Research(self,cfg,uid,reader)

    def open(self,job,stats):
        uid=actor.get()
        started=time.monotonic()
        active=[]
        for key,cfg in self.servers.items():
            if not cfg['tools'] or job.cancelled.is_set() or not self.permitted(cfg,uid):
                continue
            try:
                active.append((key,self.connect(cfg,uid,job)))
            except ERRORS as exc:
                stats['source_error']=type(exc).__name__
                stats['partial']=True
        if active or 'source_error' in stats:
            ms=round((time.monotonic()-started)*1000)
            stats['source_ms']=ms
            stats['tool_ms']+=ms
        if len(active)==1:
            return active[0][1]
        if active:
            return Bundle(active)


class Research:
    """One turn, fresh server grants and credentials that stay on the backend."""
    def __init__(self,owner,cfg,uid,reader):
        self.owner,self.cfg,self.uid,self.reader=owner,cfg,uid,reader
        self.schemas={n:reader.schemas[n] for n in cfg['tools']}
        self.descriptions={n:reads.protect(str(reader.descriptions[n] or '')) for n in self.schemas}
        self.wires={}
        for n in self.schemas:
            name=n if len(n)<=64 and "." not in n else 'source_'+hashlib.sha256(n.encode()).hexdigest()[:48]
            if name in self.wires:
                raise Denied()
            self.wires[name]=n
        self.context={context.INVENTORY if contract(n)=='house_references' else 'get_states':n
                      for n in self.schemas if contract(n) and sum(contract(x)==contract(n) for x in self.schemas)==1}

    def call(self,wire,args):
        if wire not in self.schemas or not self.owner.permitted(self.cfg,self.uid):
            raise Denied()
        self.reader.deadline=time.monotonic()+22
        result=self.reader.call(wire,args)
        if not self.owner.permitted(self.cfg,self.uid):
            raise Denied()
        return result


class Bundle:
    """Bind every model name to one server session. Do not mix inventory pairs."""
    def __init__(self,active):
        self.schemas,self.descriptions,self.wires,self.owners={},{},{},{}
        self.context={}
        self.cfg={'revision':hashlib.sha256(''.join(r.cfg['revision'] for _,r in active).encode()).hexdigest()}
        pairs=[r for _,r in active if len(r.context)==2]
        for key,r in active:
            for name,wire in r.wires.items():
                target=key+':'+wire
                if sum(name in other.wires for _,other in active)>1:
                    name='s'+key[:12]+'_'+name[:49]
                if name in self.wires:
                    raise Denied()
                self.wires[name]=target
                self.schemas[target]=r.schemas[wire]
                self.descriptions[target]=(r.cfg.get('name') or urlsplit(r.cfg['url']).netloc)+' · '+r.descriptions[wire]
                self.owners[target]=(r,wire)
                if pairs==[r]:
                    for kind,v in r.context.items():
                        if v==wire:
                            self.context[kind]=target

    def call(self,wire,args):
        if wire not in self.owners:
            raise Denied()
        session,original=self.owners[wire]
        return session.call(original,args)


def allowed(remote,name,wire,policies):
    session,original=remote.owners[wire] if isinstance(remote,Bundle) else (remote,wire)
    cfg=session.cfg
    return name==original and policies.get(cfg['url'],{}).get(original)==cfg['tools'][original]


def combine(local,wires,remote,question,endpoint,stats):
    selected=remote.wires.copy()
    if getattr(endpoint,'managed',False):
        grants=getattr(endpoint,'source_grants',{})
        selected={k:v for k,v in selected.items() if allowed(remote,k,v,grants)}
        stats['restricted_catalog']=len(selected)!=len(remote.wires)
    if not selected:
        return local,wires
    # Narrow explicit provider requests by identifiers in the live catalog.
    # Preserve the full selection for ambiguous or multi-source tasks.
    tokens=set(re.findall(r'[^\W_]+',question.casefold()))
    exact={n:v for n,v in selected.items() if v.split(':')[-1].rpartition('-')[0].casefold() in tokens}
    matches=exact or {n:v for n,v in selected.items()
             if any(len(part)>=3 and part in tokens for part in v.split(':')[-1].casefold().split('-')[:-1])}
    if not matches and any(b.get('Quelle')=='household' for b in stats.get('evidence',[])):
        providers={wire.split(':')[-1].rpartition('-')[0] for wire in remote.context.values()}
        matches={k:v for k,v in selected.items() if v.split(':')[-1].rpartition('-')[0] in providers}
    if matches and not tokens.intersection({'und','and','oder','or','auch','also','zusätzlich','plus'}):
        selected=matches
    if not wires:
        return remote,selected
    # Keep local and remote IDs separate even when both speak the same protocol.
    extra={'remote:'+v:v for v in selected.values()}
    class Combined:
        schemas={**local.schemas,**{k:remote.schemas[v] for k,v in extra.items()}}
        descriptions={**local.descriptions,**{k:remote.descriptions[v] for k,v in extra.items()}}
        def call(self,wire,args):
            if wire in extra:
                return remote.call(extra[wire],args)
            return local.call(wire,args)
    joined=wires.copy()
    for name,wire in selected.items():
        if name not in joined:
            joined[name]='remote:'+wire
    return Combined(),joined
