"""Independent Simple-API boundary. No UI or model can grant writes."""
import base64
import hashlib
import http.client
import json
import re
import ssl
import time
from email.utils import parsedate_to_datetime
from threading import local
from urllib.parse import quote
from .hub import Denied, Unclear


class AuthenticationFailed(Denied):
    pass


class WriteDenied(Denied):
    pass


def checked_id(value):
    if (not isinstance(value, str) or not re.fullmatch(r'[\w -]+(?:\.[\w -]+)+', value)
            or value.startswith('system.')):
        raise Denied()
    return value


def capabilities(p):
    switch=p['writable'] and p['type']=='boolean' and p['role'] in ('switch','switch.light')
    # A native dimmer can report a percentage scale without a unit. Never
    # infer that scale for an arbitrary level, sensor or conversion alias.
    dim=(p['writable'] and p['type']=='number' and p['role'] in ('level.dimmer','level.brightness')
         and type(p['min']) in (int,float) and p['min']==0 and p['max']==100
         and (p['unit']=='%' or p['role']=='level.dimmer' and p['unit'] in ('',None)))
    return switch,dim


def sender(value):
    return value if isinstance(value,str) and re.fullmatch(r'system\.adapter\.[\w-]+\.\d+',value) else ''


def reading(name,row):
    result=dict(id=name,value=row['val'],ts=row['ts'],ack=row['ack'],q=row.get('q',0))
    if sender(row.get('from')):
        result['reported_by']=row['from']
    return result


def input_valid(policy,row):
    source=sender(policy.get('source'))
    limit=policy.get('maxAge')
    stamp=row.get('ts')
    if (not source or source!=row.get('reported_by') or type(row.get('value')) is not bool
            or type(row.get('ack')) is not bool or type(row.get('q')) is not int or row['q']!=0
            or type(stamp) is not int or stamp<=0):
        return False
    age=time.time_ns()//1000000-stamp
    return age>=0 and (limit is None or (type(limit) is int and limit>0 and age<=limit*1000))


class Simple:
    """Fixed server-side destination, TLS verification, no redirects and no URL secrets."""
    def __init__(self, host, port, user, password, category, ca=None, scheme='https', authenticate=True, context_enabled=False, allow_admin=False):
        if not re.fullmatch(r'[\w.-]+',host) or not 1 <= port <= 65535:
            raise ValueError()
        if scheme not in ('http','https') or type(authenticate) is not bool:
            raise ValueError()
        self.scheme=scheme
        self.allow_admin=allow_admin is True
        if authenticate and user.lower() in ('admin','system.user.admin') and (not self.allow_admin or scheme!='https'):
            raise Denied()
        if authenticate and (not re.fullmatch(r'[\w.-]+',user) or user.startswith('system.user.') or not password):
            raise Denied()
        self.host, self.port = host, port
        self.clock = local()
        self.tls = ssl.create_default_context(cafile=ca) if scheme=='https' else None
        self.auth = 'Basic '+base64.b64encode(f'{user}:{password}'.encode()).decode() if authenticate else None
        self.context_enabled=context_enabled is True
        self.category = None if category is None else checked_id(category)
        if category is not None and not category.startswith('enum.'):
            raise Denied()

    def _request(self, path, auth=True, *, body=None):
        conn = (http.client.HTTPSConnection(self.host,self.port,timeout=3,context=self.tls)
                if self.scheme=='https' else http.client.HTTPConnection(self.host,self.port,timeout=3))
        try:
            headers = {'Cache-Control':'no-store'}
            if auth and self.auth:
                headers['Authorization'] = self.auth
            if body is not None:
                headers['Content-Type']='text/plain; charset=utf-8'
                conn.request('POST',path,body=body,headers=headers)
            else:
                conn.request('GET',path,headers=headers)
            response = conn.getresponse()
            date = response.getheader('Date')
            self.clock.source_ms = int(parsedate_to_datetime(date).timestamp())*1000 if date else None
            if response.status == 401:
                raise AuthenticationFailed()
            if response.status == 403 and path.startswith('/set/'):
                raise WriteDenied()
            if response.status == 403:
                raise Denied()
            if response.status != 200:
                raise Unclear()
            if body is not None:
                response.read()
                return {}
            result = json.load(response)
            if not isinstance(result,dict) or result.get('error'):
                raise Unclear()
            return result
        finally:
            conn.close()

    def categories(self):
        path='/objects?pattern=enum.*&type=enum'
        if self.auth:
            try:
                self._request(path,False)
            except Denied:
                pass
            else:
                raise Denied('Anonymer Zugriff möglich')
        rows=self._request(path)
        return sorted(k for k,v in rows.items() if k.startswith('enum.') and v.get('type')=='enum')

    def object(self, name):
        key=quote(checked_id(name),safe='')
        kind='enum' if name==self.category else 'state'
        row=self._request('/objects?pattern='+key+'&type='+kind).get(name)
        if not row or row.get('_id')!=name:
            raise Unclear()
        return row

    def snapshot(self):
        if not self.category:
            raise Denied()
        enum=self.object(self.category)
        members=enum['common'].get('members',[])
        if enum['type']!='enum' or not isinstance(members,list) or len(set(members))!=len(members):
            raise Unclear()
        result={}
        for name in sorted(members):
            obj=self.object(name)
            if obj['type']!='state' or obj['common'].get('read') is not True:
                raise Unclear()
            spec=obj['common']
            target=spec.get('alias',{}).get('id',name)
            if not isinstance(target,str):
                raise Unclear()
            physical=self.object(target) if target!=name else obj
            raw=physical['common']
            if (physical['type']!='state' or 'alias' in raw or raw.get('read') is not True
                    or any(spec.get(k)!=raw.get(k) for k in ('type','min','max','unit'))
                    or set(spec.get('alias',{}))-{'id'}):
                raise Unclear()
            # Changes to binding, source or capability invalidate the approval.
            fingerprint=hashlib.sha256(json.dumps([self.host,getattr(self,'identity_port',self.port),self.category,name,target,spec,raw],
                                                   sort_keys=True).encode()).hexdigest()
            result[name]=dict(id=name,target=target,key=fingerprint,role=spec['role'],
                              type=spec['type'],unit=spec.get('unit'),min=spec.get('min'),
                              max=spec.get('max'),writable=spec.get('write') is True and raw.get('write') is True)
        if self.object(self.category)!=enum:
            raise Unclear()
        return result

    def state(self,name):
        row=self._request('/get/'+quote(checked_id(name),safe=''))
        if row.get('_id')!=name or row.get('type')!='state':
            raise Unclear()
        return reading(name,row)


    def close(self):
        pass

    def write(self,target,value):
        row=self._request('/set/'+quote(checked_id(target),safe='')+'?value='+str(value).lower())
        if row.get('id')!=target or type(row.get('val'))!=type(value) or row['val']!=value:
            raise Unclear()

    def post_status(self,path,body):
        self._request('/setValueFromBody/'+checked_id(path)+'.inbox',body=body.encode())


def client(cfg):
    options={k:v for k,v in cfg.items() if k not in ('transport','alternate','identity_port')}
    kind=cfg.get('transport','simple')
    if kind in ('ws','standalone','socketio'):
        from .websocket_io import Web
        api=Web(protocol=kind,**options)
    elif kind=='simple':
        api=Simple(**options)
    else:
        raise ValueError()
    api.identity_port=cfg.get('identity_port',api.port)
    return api


class Direct:
    """One turn. Grants come exclusively from the trusted local selection."""
    def __init__(self, api, job, grants, revision, reserve, rooms=()):
        self.rooms=rooms
        self.api,self.job,self.grants,self.revision,self.reserve=api,job,grants,revision,reserve
        self.deadline=time.monotonic()+15
        self.descriptions={'james-inventory-device_catalog':'Lokale Geräteauswahl'}
        self.observed={}
        self.model_reads=False

    def selection(self):
        if not any(g.get('read') for g in self.grants.values()):
            return []
        points=[]
        for p in self.api.snapshot().values():
            grant=self.grants.get(p['key'])
            if not grant or not grant.get('read'):
                continue
            switch,dim=capabilities(p)
            points.append(dict(p,report=grant.get('report'),article=grant.get('article',''), writable=switch and p['writable'],name=grant['name'],room=grant['room'],device=grant['device'],
                               aliases=grant['aliases'],function=grant['function'],read=True,
                               write=switch and p['writable'] and grant.get('write') is True,
                               dim=dim and p['writable'] and grant.get('dim') is True,
                               dimmer=dict(target=p['target'],max=100) if dim else None))
        return points

    def dispatch(self,operation,**args):
        points=self.selection()
        if operation=='catalog':
            self.observed={p['key']:p for p in points}
            return dict(revision=self.revision,points=points,
                        rooms=sorted(set(self.rooms)|{p['room'] for p in points if p['room']}))
        if operation!='switch' or args.get('revision')!=self.revision:
            raise Denied()
        p=self.observed.get(args['key'])
        if not p or p.get('report') or p not in points or self.job.cancelled.is_set():
            raise Denied()
        v=args['value']
        if args.get('mode')=='dim':
            if not p['dim'] or type(v)!=int or not 1<=v<=100:
                raise Denied()
        elif not p['write'] or type(v)!=bool:
            raise Denied()
        if not self.reserve(self.job.id,self.revision,p['key']):
            raise Denied()
        # No retry. Existing devices.switch independently reads the target and checks ACK.
        target=p['target']
        # Last metadata response before sending. HTTP Date has second precision.
        source_ms=self.api.clock.source_ms
        if not source_ms:
            raise Unclear()
        self.api.write(target,v)
        return source_ms

    def overview(self,question):
        """For chat-only endpoints, resolve explicit inventory requests before inference."""
        from . import context, reads
        if not self.observed or not self.api.context_enabled or reads.credential(question):
            return
        tokens=set(context.words(context.norm(question)))
        readings=context.wants_readings(question)
        if not tokens & {'welche','welchen','welcher','liste','zeige','which','what','list','show'} and not readings:
            return
        devices=readings or tokens & {'geraete','geraeten','devices','eigenschaften','properties'}
        if not devices and not tokens & {'raeume','raeumen','rooms'}:
            return
        rooms={p['room'] for p in self.observed.values() if p['room'] and
               set(context.words(context.norm(p['room'])))<=tokens}
        if devices:
            names={v for p in self.observed.values() for v in [p['name'],*p['aliases']]
                   if v and set(context.words(context.norm(v)))<=tokens}
            if len(rooms)>1 or len(names)>1:
                return
            args={}
            if rooms:
                args['room']=next(iter(rooms))
            if names:
                args['query']=next(iter(names))
            if not args and not tokens & {'geraete','geraeten','devices','alle','alles','all','every','everything'}:
                return
            return 'list_devices',args
        return 'list_rooms',{}

    def research(self):
        """One adapter supplies metadata and fresh readings, never a write contract."""
        from .catalog import IO
        if not self.observed or not self.api.context_enabled:
            return {}
        query=dict(type='string')
        self.model_reads=True
        self.schemas={}
        def register(name,description,props,required=()):
            self.schemas[IO+name]=dict(type='object',properties=props,required=list(required),
                                       additionalProperties=False)
            self.descriptions[IO+name]=description
        register('list_rooms','List rooms with readable devices.',{})
        register('list_devices','Find permitted properties and IDs by optional room or substring query.',
                 dict(room=query,query=query))
        register('get_states','Read current values by exact property IDs. Check timestamp, unit, ack and quality.',
                 dict(ids=dict(type='array',items=query,minItems=1)),['ids'])
        return {key[len(IO):]:key for key in self.schemas}

    def call(self,wire,args):
        from . import context
        if wire==context.INVENTORY and self.api.context_enabled:
            query=set(context.words(context.norm(args['body']['query'])))
            rows=[]
            for point in self.observed.values():
                row=dict(id=point['id'],source_id=point['target'],device_id=point['device'],
                         name=point['name'],label=point['function'],role=point['role'],
                         rooms=[point['room']],synonyms=point['aliases'],unit=point.get('unit'))
                # Apply the same compound-name parsing to the index and the request.
                for label in (point['name'],*point['aliases']):
                    for part in context.requests(label):
                        row['synonyms']=[*row['synonyms'],*part['names']]
                names=context.terms(row,('name','label','rooms','synonyms'))
                matched=query & names
                if not matched:
                    continue
                prop=context.property_of(row)
                row.update(property=prop,n=2*len(matched)+3*int(prop in query))
                rows.append(row)
            return dict(revision=self.revision,items=sorted(rows,key=lambda r:-r['n']),total=len(rows))
        from .catalog import IO
        points=[p for p in self.selection() if self.observed.get(p['key'])==p]
        if wire==IO+'list_rooms' and not args and self.api.context_enabled:
            return dict(rooms=sorted({p['room'] for p in points if p['room']}))
        if wire==IO+'list_devices' and self.api.context_enabled:
            if set(args)-{'room','query'} or not all(isinstance(v,str) for v in args.values()):
                raise Denied()
            room=context.norm(args.get('room',''))
            term=context.norm(args.get('query',''))
            return dict(properties=[{k:p[k] for k in ('room','name','function','role','id','unit')}
                for p in points if (not room or context.norm(p['room'])==room)
                and any(term in context.norm(v) for v in (p['name'],p['function'],p['id'],*p['aliases']))])
        ids=args.get('ids')
        if (wire!=IO+'get_states' or set(args)!={'ids'} or not isinstance(ids,list)
                or not ids or not all(isinstance(i,str) for i in ids)):
            raise Denied()
        allowed={p['id']:p for p in points}
        if not self.model_reads:
            # Core may read a verified physical binding. Model requests use published IDs only.
            allowed.update({p['target']:p for p in points})
        if not set(ids)<=allowed.keys():
            raise Denied()
        states=[]
        for i in dict.fromkeys(ids):
            point=allowed[i]
            row=dict(self.api.state(i),unit=point['unit'])
            policy=point.get('report')
            if policy:
                # Never turn an incoming report into an acknowledgement.
                if not input_valid(policy,row):
                    row['value']=None
                    row['error']='invalid_report'
                else:
                    row['reported_only']=True
            else:
                row.pop('reported_by',None)
            states.append(row)
        return dict(states=states)
