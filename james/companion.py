"""Opt-in, outbound ioBroker telemetry. No chat text or commands."""
import hashlib
import json
import re
import secrets
import threading
import time
from pathlib import Path
from .direct import client

DEFAULT = '0_userdata.0.Home-Services.JamesCortex'
VERSION = '1.0.0'


def stamp():
    return time.time_ns() // 1000000


def binding(cfg):
    # A different endpoint or identity always requires a fresh opt-in.
    return hashlib.sha256(json.dumps([cfg.get('identity_port',cfg.get('port')) if k=='port' else cfg.get(k) for k in
        ('scheme','host','port','user','category','ca','authenticate')]).encode()).hexdigest()


def script(path):
    if not isinstance(path,str) or not re.fullmatch(r'0_userdata\.0(?:\.[A-Za-z0-9_-]+)+',path):
        raise ValueError()
    return Path(__file__).with_name('companion.js').read_text(encoding='utf8').replace(DEFAULT,path,1)


def transmit(cfg,path,packet):
    api=client(cfg)
    try:
        return deliver(api,path,packet)
    finally:
        api.close()


def deliver(api,path,packet):
    inbox=path+'.inbox'
    obj=api.object(inbox)
    common=obj.get('common',{})
    if (obj.get('native',{}).get('jamesStatus')!=1 or common.get('type')!='string'
            or common.get('write') is not True or 'alias' in common):
        return 'helperMissing'
    version=api.state(path+'.version')
    if version['value']!=VERSION or not version['ack'] or version['q']:
        return 'helperUpdate'
    api.post_status(path,json.dumps(packet,separators=(',',':')))
    for delay in (.1,.25,.5,1,2,3):
        time.sleep(delay)
        receipt=api.state(path+'.receipt')
        if receipt['value']==packet['nonce'] and receipt['ack'] and not receipt['q']:
            return 'helperOK'
    return 'helperNoAck'


class Publisher:
    def __init__(self,broker,file):
        self.broker=broker
        self.file=file
        self.lock=threading.Lock()
        self.event=threading.Event()
        self.worker=None
        self.checks={}
        self.activity=None
        self.result=''
        self.sent=0
        self.mode='follow'
        self.port=None
        self.path=DEFAULT
        self.target=''
        if file.exists():
            try:
                x=json.loads(file.read_text())
                script(x['path'])
                self.mode=x.get('mode','follow')
                self.port=x.get('port')
                self.path=x['path']
                self.target=x['target']
            except (OSError,ValueError,TypeError,KeyError):
                self.result='helperFail'
        if self.enabled():
            self.start()

    def enabled(self):
        return bool(self.broker.config and self.target==binding(self.broker.config))

    def start(self):
        if not self.worker:
            self.worker=threading.Thread(target=self.loop,daemon=True)
            self.worker.start()
        self.event.set()

    def endpoint(self,cfg,mode,port):
        if mode=='follow' or mode==cfg.get('transport','simple'):
            return cfg
        if mode not in ('ws','simple'):
            raise ValueError()
        if cfg.get('alternate',{}).get('transport','simple')==mode and cfg.get('alternate'):
            return cfg['alternate']
        if cfg.get('scheme')!='https' or type(port)!=int or not 1<=port<=65535:
            raise ValueError()
        return dict(cfg,transport=mode,port=port)

    def save(self,path,target,mode='follow',port=None):
        tmp=self.file.with_suffix('.tmp')
        tmp.write_text(json.dumps(dict(path=path,target=target,mode=mode,port=port)),encoding='utf8')
        tmp.chmod(0o600)
        tmp.replace(self.file)
        self.mode,self.port=mode,port
        self.path,self.target=path,target
        self.result,self.sent='',0
        self.activity=None
        if target:
            self.start()

    def reset(self):
        with self.lock:
            if self.target:
                self.save(self.path,'')

    def manage(self,d):
        with self.lock:
            cfg=self.broker.config
            if not cfg:
                raise ValueError()
            op=d['action']
            path=d.get('path',self.path)
            code=script(path)
            if op=='save':
                if d.get('binding')!=binding(cfg) or type(d.get('enable')) is not bool:
                    raise ValueError()
                mode,port=d.get('mode','follow'),d.get('port')
                if mode not in ('ws','simple','follow'):
                    raise ValueError()
                if d['enable']:
                    self.endpoint(cfg,mode,port)
                self.save(path,binding(cfg) if d['enable'] else '',mode,port)
            elif op not in ('view','preview'):
                raise ValueError()
            return dict(code=code,path=path,version=VERSION,binding=binding(cfg),
                        active=cfg.get('transport','simple'),mode=self.mode,port=self.port,
                        alternate=cfg.get('alternate',{}).get('port'),
                        enabled=self.enabled(),result=self.result,sent=self.sent,links=self.links(labels=True))

    def record(self,s):
        if self.enabled():
            self.activity=dict(at=stamp(),route=s.get('route') if s.get('route') in ('A','B','C') else 'local',
                               durationMs=s.get('total_ms',0),modelCalls=s.get('rounds',0),toolMs=s.get('tool_ms',0))
            self.event.set()

    def checked(self,kind,key,ok):
        if key:
            self.checks[(kind,key)]=('ready' if ok else 'error',stamp())

    def links(self,labels=False):
        core=self.broker.core
        rows=[]
        def add(kind,key,label='',parent=None,**fields):
            if labels:
                fields["label"]=label
            status,at=self.checks.get(parent or (kind,key),('pending',0))
            if kind in ('io','db'):
                from datetime import datetime
                last=core.settings.last.get(kind,{})
                if last.get('at'):
                    when=int(datetime.fromisoformat(last['at']).timestamp()*1000)
                    if when>at:
                        status,at=last['state'],when
            if status=='ready' and (not at or stamp()-at>300000):
                status='pending'
            uid=hashlib.sha256((kind+':'+key).encode()).hexdigest()[:24]
            rows.append(dict(key=uid,kind=kind,status=status,checkedAt=at,**fields))
        add('db','active')
        if self.broker.config:
            add('io',binding(self.broker.config))
        for key in core.databases.saved:
            add('postgres',key,core.databases.saved.get(key,{}).get('name',''))
        for row in core.registry.config['servers']:
            add('model',row['id'],row.get('name',''))
        for key,c in core.sources.servers.items():
            add(c.get('kind','mcp'),key,c.get('name',''),approved=len(c['tools']),available=c.get('total',len(c.get('labels',{})) or None))
            groups={}
            for name in set(c.get('labels',{})) | set(c.get('origins',{})):
                meta=c.get('labels',{}).get(name,{})
                group=meta.get('group') or c.get('origins',{}).get(name)
                if group:
                    groups.setdefault(group,set()).add(name)
            for group,names in groups.items():
                add('source',key+':'+group,c.get('name','')+' / '+group,
                    parent=(c.get('kind','mcp'),key),available=len(names),
                    approved=len(names.intersection(c['tools'])))
        return rows

    def loop(self):
        while True:
            self.event.wait(30)
            self.event.clear()
            cfg=path=None
            try:
                with self.lock:
                    if not self.enabled():
                        continue
                    cfg=self.broker.config
                    path=self.path
                    dest=self.endpoint(cfg,self.mode,self.port)
                    packet=dict(protocol=1,nonce=secrets.token_hex(16),at=stamp(),links=self.links(),activity=self.activity)
                if dest is cfg:
                    result=deliver(self.broker.core.direct.api,path,packet)
                else:
                    result=transmit(dest,path,packet)
            except Exception:
                result='helperFail'
            with self.lock:
                if self.enabled() and self.broker.config is cfg and path==self.path:
                    self.result,self.sent=result,stamp()
