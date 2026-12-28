"""Isolated multi-user HTTPS service."""
import socket
import json, hashlib, os, secrets, ssl, threading, sqlite3
from pathlib import Path
from http.server import ThreadingHTTPServer
from urllib.parse import urlparse
from .server import Handler, ASSETS, STATIC
from .core import Core
from .store import Store
from .selection import Selection, actor
from .direct import client, AuthenticationFailed, Denied, Unclear
from . import pg, accounts, sources, voices
from .model_registry import Registry
from types import SimpleNamespace

ROOT=Path('/var/lib/james-core')
CONFIG=ROOT/'setup.json'
BROKER=ROOT/'io.json'
LOCK=threading.Lock()
ASSETS.update({'/voices.js':('voices.js','text/javascript'),'/setup.js':('setup.js','text/javascript'),'/setup.css':('setup.css','text/css'),
               '/setup.json':('setup.json','application/json'),'/app':('index.html','text/html')})

def save(path,data):
    temp=path.with_suffix('.tmp')
    temp.write_text(json.dumps(data),encoding='utf8')
    temp.replace(path)

def load(path):
    return json.loads(path.read_text(encoding='utf8'))

def certificate(text,name):
    if not text:
        return None
    if not text.startswith('-----BEGIN CERTIFICATE-----') or 'PRIVATE KEY' in text:
        raise ValueError()
    ssl.create_default_context(cadata=text)
    path=ROOT/(name+'-'+hashlib.sha256(text.encode()).hexdigest()+'.pem')
    if not path.exists():
        path.write_text(text,encoding='ascii')
    return str(path)

class Connection:
    """One device connection, optionally with a second verified transport. Only an explicit save activates a preview."""
    def __init__(self,core):
        self.core=core
        self.pending=None
        self.config=load(BROKER) if BROKER.exists() else None
        if self.config:
            self.config.setdefault('scheme','https')
            self.config.setdefault('authenticate',True)
            api=client(self.config)
            core.direct=Selection(core.store,api)
            core.settings.broker(api)
            if hasattr(api,'watch'):
                threading.Thread(target=self.resume,args=(api,),daemon=True).start()

    @staticmethod
    def resume(api):
        while not api.closed.is_set():
            try:
                api.watch(api.snapshot())
                return
            except (AuthenticationFailed,Denied):
                return
            except Exception:
                api.closed.wait(30)

    def summary(self):
        c=self.config
        if not c:
            return {}
        other=c.get('alternate',{})
        return dict(allow_admin=c.get('allow_admin',False),transport=c.get('transport','simple'),alternate=other.get('port'),context_enabled=c.get("context_enabled",False),authenticate=c["authenticate"],address=f"{c['scheme']}://{c['host']}:{c['port']}",user=c['user'],
                    category=c['category'],pem=Path(c['ca']).read_text() if c.get('ca') else '')

    def run(self,data):
        from .i18n import strings
        labels=strings(self.core.settings.general['language'])['broker']
        with LOCK:
            try:
                return self.process(data,labels)
            except ssl.SSLError:
                reason='tls'
            except AuthenticationFailed:
                reason='auth' if data.get('authenticate',True) else 'needsAuth'
            except Unclear:
                reason='unsuitable'
            except Denied as exc:
                if str(exc)=='adminConsent':
                    return dict(message=labels['defaultNotice'],error='defaultNotice')
                reason='anonymous' if str(exc)=='Anonymer Zugriff möglich' else 'denied'
            except (ConnectionError,TimeoutError,socket.gaierror):
                reason='network'
            except OSError:
                reason='network'
            except Exception:
                reason='format'
            return dict(message=labels[reason],error=reason)

    def process(self,d,t):
        op=d['action']
        def fail(reason):
            return dict(error=reason,message=t[reason])
        if op=='view':
            return dict(config=self.summary())
        if op=='remove':
            if not self.config or d.get('config')!=self.summary():
                return fail('changed')
            with self.core.lock:
                if self.core.job:
                    return fail('busy')
                revision,previous=self.core.direct.current()
                self.core.direct._save(revision,{})
                try:
                    self.core.publisher.reset()
                    BROKER.unlink()
                except OSError:
                    self.core.direct._save(revision+1,previous)
                    raise
                self.core.direct.api.close()
                self.core.direct=self.config=self.pending=None
                self.core.settings.checks.pop('io',None)
                self.core.settings.last.pop('io',None)
            return dict(config={},settings=self.core.settings.view(),message=t['removed'])
        if op=='discover':
            self.pending=None
            kind=d.get('transport','simple')
            if kind not in ('ws','standalone','socketio','simple'):
                return fail('format')
            url=urlparse(d['address'])
            if url.scheme not in ('https','http') or not url.hostname or url.username is not None or url.password is not None or url.path not in ('','/') or url.query or url.fragment or url.port==0:
                return fail('mismatch')
            use=d.get('authenticate',True)
            if type(use) is not bool:
                return fail('format')
            if url.scheme=='http' and d.get('acceptHttp') is not True:
                return fail('httpWarn')
            if kind!='simple' and use and url.scheme!='https':
                return fail('wsTLS')
            try:
                ca=certificate(d.get('pem','').strip(),'io') if url.scheme=='https' else None
            except (ValueError,ssl.SSLError):
                return fail('tls')
            cfg=dict(host=url.hostname,port=url.port or (443 if url.scheme=='https' else 80),
                     scheme=url.scheme,authenticate=use,user=d.get('user','') if use else '',ca=ca)
            cfg['transport']=kind
            if d.get('allow_admin') is True:
                cfg['allow_admin']=True
            if use and cfg['user'].lower()=='admin' and (not cfg.get('allow_admin') or url.scheme!='https'):
                return fail('adminNotice')
            if not use and kind=='simple' and not cfg.get('allow_admin'):
                return fail('defaultNotice')
            prior=self.config or {}
            peer=prior.get('alternate',{}) if kind!=prior.get('transport','simple') else prior
            same=all(peer.get(k,'simple' if k=='transport' else None)==v for k,v in cfg.items())
            if not same and d.get('reuse') is True and prior and kind!=prior.get('transport','simple'):
                same=cfg['scheme']=='https' and all(prior.get(k)==cfg[k] for k in ('host','user','scheme','ca','authenticate'))
                peer=prior
            cfg['password']=(d.get('password') or (peer['password'] if same else '')) if use else ''
            if use and (not cfg['password'] or not cfg['user']):
                return fail('account')
            test=client(dict(cfg,category=None))
            try:
                cats=test.categories()
            finally:
                test.close()
            ticket=secrets.token_urlsafe(24)
            self.pending=dict(ticket=ticket,cfg=cfg,cats=cats,preview=None)
            preferred=d.get('expected','')
            msg='none' if not cats else 'missing' if preferred and preferred not in cats else 'select'
            return dict(ticket=ticket,categories=cats,message=t[msg])
        draft=self.pending
        if not draft or d.get('ticket')!=draft['ticket']:
            return fail('changed')
        category=d.get('category')
        if not category or category not in draft['cats']:
            return fail('missing')
        cfg=dict(draft['cfg'],category=category,context_enabled=d.get('context_enabled') is True)
        old_cfg=self.config or {}
        same=all(cfg[k]==old_cfg.get(k) for k in ('host','scheme','authenticate','user','category','ca'))
        switching=bool(old_cfg and old_cfg.get('transport','simple')!=cfg['transport'])
        if switching and not same:
            return fail('wsMismatch')
        same=same and (switching or old_cfg['port']==cfg['port'])
        if same:
            cfg['identity_port']=old_cfg.get('identity_port',old_cfg['port'])
            if switching:
                cfg['alternate']={k:v for k,v in old_cfg.items() if k!='alternate'}
            elif old_cfg.get('alternate'):
                cfg['alternate']=old_cfg['alternate']
        api=client(cfg)
        try:
            return self.check_points(op,d,t,fail,cfg,api,category,draft,same,switching)
        finally:
            if not self.core.direct or self.core.direct.api is not api:
                api.close()

    def check_points(self,op,d,t,fail,cfg,api,category,draft,same,switching):
        if category not in api.categories():
            return fail('missing')
        points=api.snapshot()
        if not points:
            draft['preview']=None
            return fail('empty')
        selection=Selection(self.core.store,api)
        rev,old=selection.current()
        keys={p['key'] for p in points.values()}
        if op=='save' and draft['preview']!=(category,rev,keys):
            return fail('changed')
        if switching and set(old)!=keys:
            return fail('wsMismatch')
        rows,preview={},[]
        for name,p in points.items():
            # Discovery proves readability, never a successful action.
            # Incoming reports can legitimately carry ack=false.
            api.state(name)
            prior=old.get(p['key'],{}).get('grant') if same else None
            rows[p['key']]=dict(point=p,grant=prior)
            preview.append(dict(id=name,role=p['role'],target=p['target'],assigned=bool(prior)))
        if hasattr(api,'watch'):
            api.watch(points)
        if op=='preview':
            draft['preview']=(category,rev,keys)
            return dict(points=preview,message=t['review'])
        if op!='save':
            return fail('format')
        with self.core.lock:
            if self.core.job:
                return fail('busy')
            selection._save(rev,rows)
            try:
                if not same:
                    self.core.publisher.reset()
                save(BROKER,cfg)
            except OSError:
                selection._save(rev+1,old)
                raise
            if self.core.direct:
                self.core.direct.api.close()
            self.config=cfg
            self.pending=None
            self.core.direct=selection
            self.core.settings.broker(api)
            self.core.settings.last.pop('io',None)
        self.core.settings.check('io')
        return dict(config=self.summary(),settings=self.core.settings.view(),
                    message=t['mapped'].format(count=len(rows)))


def open_core(server,cfg):
    db=cfg.get('pg')
    path=ROOT/'local.sqlite'
    store=pg.PgStore(path,db) if db else Store(path)
    core=Core(store,dict(models=[],timezone=cfg['zone']),'')
    if db:
        core.settings.register('db','PostgreSQL',store.verify)
    with store.db() as conn:
        first=conn.execute('SELECT body FROM preferences WHERE id=1').fetchone() is None
    if first:
        core.settings.save(dict(name=cfg['name'],language=cfg['language'],zone=cfg['zone']))
    from .databases import Profiles
    from . import library
    library.initialize(store)
    core.memory=library.Library(store,1,'')
    core.databases=Profiles(ROOT,db)
    core.sources=sources.Sources(ROOT/'sources.json')
    core.registry=Registry(ROOT/'models.json',getattr(server,'server_address',None))
    server.broker=Connection(core)
    from .companion import Publisher
    core.publisher=Publisher(server.broker,ROOT/'companion.json')
    core.voices=voices.Voices(ROOT/'voices.json',lambda: (core.direct or Selection(core.store,None)).view()['rooms'])
    from .voice_bridge import Bridge
    bridge=core.voices.bridge=Bridge(core,getattr(server,'server_address',('127.0.0.1',))[0])
    try:
        bridge.apply(core.voices.cfg['items'])
        bridge.warm()
    except (ValueError,OSError):
        bridge.status='vOffline'
    server.core=core

class Web(Handler):
    def reply(self,value,code=200):
        # Presentation is request-local. Never mutate the shared installation defaults.
        if isinstance(value,dict) and getattr(self,'identity',None):
            if 'settings' in value and isinstance(value['settings'],dict):
                value=dict(value,settings=self.preferences(value['settings']))
            elif 'general' in value and 'labels' in value:
                value=self.preferences(value)
        return super().reply(value,code)

    def preferences(self,view):
        from .i18n import strings
        user=self.identity
        defaults=view['general']
        override=user['ui_language']
        lang=override or defaults['language']
        result=dict(view,general=dict(defaults,language=lang),labels=strings(lang),
                    personal=dict(name=user['name'],admin=bool(user['admin']),
                                  devices='control' if user['admin'] else user['devices'],
                                  language=override,defaultLanguage=defaults['language']))
        if not user['admin']:
            result['items']=[]
        return result

    def allowed(self):
        if self.headers.get('Host')!=self.server.authority:
            return False
        if self.command=='GET' and self.path in ASSETS and self.path!='/app':
            return True
        origin='https://'+self.server.authority
        if self.headers.get('Origin',origin)!=origin or self.headers.get('Sec-Fetch-Site','none') not in ('same-origin','none'):
            return False
        if self.command=='POST' and self.headers.get('Origin')!=origin:
            return False
        if self.path in ('/api/session','/api/login','/api/claim','/api/register','/logout'):
            return True
        if not hasattr(self,'identity'):
            self.identity=accounts.current(self.headers, not (self.command=='GET' and self.path=='/api/settings'))
        user=self.identity
        if not user:
            return False
        self.shared_devices=user['admin'] or user['devices'] in ('read','control')
        if self.path=='/api/devices':
            return bool(self.shared_devices)
        if self.path=='/api/personal':
            return self.command=='POST' and bool(self.server.core)
        if self.path=='/api/settings':
            return bool(self.server.core) and (self.command=='GET' or bool(user['admin']))
        if self.path=='/api/check':
            return bool(user['admin'])
        if self.path.startswith('/api/profile') and not user['admin']:
            return False
        if self.path in ('/api/accounts','/api/setup','/api/broker','/api/models','/api/sources','/api/databases','/api/companion','/api/release'):
            return bool(user['admin'])
        if not CONFIG.exists():
            return bool(user['admin'])
        if not user['admin'] and self.command=='POST' and self.path not in ('/api/memory','/api/voices','/api/ask','/api/stop','/api/progress','/api/conversations'):
            return False
        if self.server.core and user['id']==1:
            self.server.core.memory.fallback=user['name']
        if user['id']!=1 and not getattr(self,'personal',False):
            with LOCK:
                uid=user['id']
                if uid not in self.server.members:
                    directory=ROOT/'members'/str(uid)
                    directory.mkdir(parents=True,exist_ok=True)
                    self.server.members[uid]=Core(Store(directory/'local.sqlite'),dict(models=[],timezone=load(CONFIG)['zone']),'')
                member=self.server.members[uid]
                if member.memory is None:
                    from .library import Library
                    member.memory=Library(self.server.core.store,uid,user['name'])
                    member.memory.personal_store=member.store
                member.memory.fallback=user['name']
                member.voices=self.server.core.voices
                member.settings=self.server.core.settings
                member.publisher=self.server.core.publisher
                member.sources=self.server.core.sources
                member.direct=self.server.core.direct
                member.registry=self.server.core.registry
                self.server=SimpleNamespace(core=member,authority=self.server.authority,lab_token=None)
                if user['admin']:
                    self.server.broker=True
                self.personal=True
        return True

    def redirect(self):
        self.send_response(303)
        self.send_header('Location','/')
        self.send_header('Content-Length','0')
        self.send_header('Cache-Control','no-store')
        self.end_headers()

    def do_GET(self):
        try:
            self.get_request()
        except sqlite3.Error:
            self.reply(dict(error='accountError'),503)

    def get_request(self):
        if not self.allowed():
            return self.redirect() if self.path=='/app' else self.reply({},401)
        if self.path=='/api/session':
            user=accounts.current(self.headers,False)
            return self.reply(dict(**accounts.public_state(),signed=bool(user),admin=bool(user and user['admin']),ready=bool(self.server.core)))
        if self.path=='/':
            body=(STATIC/'setup.html').read_bytes()
            self.send_response(200)
            self.send_header('Content-Length',str(len(body)))
            self.send_header('Content-Type','text/html; charset=utf-8')
            self.send_header('Content-Security-Policy',"default-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
            self.send_header('Cache-Control','no-store')
            self.end_headers()
            return self.wfile.write(body)
        if self.path=='/app':
            if not self.server.core:
                return self.redirect()
            body=(STATIC/'index.html').read_bytes()
            self.headers_for(200,'text/html',len(body))
            return self.wfile.write(body)
        if self.path not in ASSETS and not self.server.core:
            return self.reply({},409)
        return super().do_GET()

    def do_POST(self):
        try:
            self.post_request()
        except sqlite3.Error:
            self.reply(dict(error='accountError'),503)

    def post_request(self):
        if not self.allowed():
            return self.reply({},403 if getattr(self,'identity',None) else 401)
        if self.path=='/api/voices':
            try:
                n=int(self.headers['Content-Length'])
                if (not 0<n<=2000000 or 'Transfer-Encoding' in self.headers
                        or self.headers.get_content_type()!='application/json'):
                    raise ValueError()
                data=json.loads(self.rfile.read(n))
                core=self.server.core
                result=core.voices.manage(data,self.identity['id'],self.identity['admin'],core.store)
            except Exception as exc:
                result=dict(problem=voices.error(exc))
            return self.reply(result)
        if self.path=='/api/conversations':
            core=self.server.core
            if not core or self.headers.get_content_type()!='application/json' or 'Transfer-Encoding' in self.headers:
                return self.reply({},400)
            try:
                size=int(self.headers.get('Content-Length',0))
                if not 0<size<=8388608:
                    raise ValueError()
                data=json.loads(self.rfile.read(size))
                if data.get('action')=='search' and isinstance(data.get('query'),str):
                    return self.reply(dict(ids=core.store.search_chats(data['query'])))
                if data.get('action')!='remove' or data.get('confirmed') is not True:
                    raise ValueError()
                with core.lock:
                    if core.job:
                        return self.reply({},409)
                    core.store.remove_chats(data['snapshot'])
                    return self.reply(dict(removed=len(data['snapshot'])))
            except (ValueError,TypeError,AttributeError,KeyError):
                return self.reply({},409)
        if self.path=='/logout':
            accounts.logout(self.headers)
            self.send_response(204)
            self.send_header('Set-Cookie','__Host-james=; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=0')
            self.end_headers()
            return
        if self.path in ('/api/login','/api/claim','/api/register','/api/accounts','/api/models','/api/devices','/api/personal','/api/sources','/api/databases','/api/companion','/api/release'):
            try:
                size=int(self.headers.get('Content-Length',0))
                if not 0<size<=65536 or self.headers.get_content_type()!='application/json' or 'Transfer-Encoding' in self.headers:
                    raise ValueError()
                data=json.loads(self.rfile.read(size))
                if not isinstance(data,dict):
                    return self.reply({},400)
                action=self.path.split('/')[-1]
                if action=='release':
                    if not self.identity or not self.identity['admin']:
                        return self.reply({},403)
                    from . import releases, VERSION
                    return self.reply(releases.check(VERSION))
                if action=='companion':
                    with LOCK:
                        try:
                            return self.reply(self.server.core.publisher.manage(data))
                        except (OSError,ValueError,TypeError,KeyError):
                            return self.reply(dict(problem='helperFail'))
                if action=='databases':
                    try:
                        core=self.server.core
                        result=core.databases.manage(data,self.identity['id'])
                        if data['action']=='check':
                            core.publisher.checked('db' if data['id']=='active' else 'postgres',data['id'],result['ok'])
                        return self.reply(result)
                    except (ValueError,TypeError,KeyError,AttributeError,OSError):
                        return self.reply(dict(problem='dbInvalid'))
                if action=='sources':
                    try:
                        core=self.server.core
                        view=core.sources.manage(data,self.identity['id'])
                        if data['action'] in ('save','probe'):
                            core.publisher.checked(data.get('kind',view.get('kind','mcp')),view.get('id') or data.get('id'),True)
                        model=core.models.get(core.registry.config['default'],{}) if core.registry else {}
                        return self.reply(dict(view,managed=getattr(model.get('endpoint'),'managed',False)))
                    except sources.ERRORS as exc:
                        if data.get('action')=='probe':
                            core.publisher.checked(data.get('kind','mcp'),data.get('id'),False)
                        reason=('sourceDenied' if isinstance(exc,Denied) else 'sourceTLS' if isinstance(exc,ssl.SSLError)
                                else 'sourceOffline' if isinstance(exc,OSError) else 'sourceInvalid')
                        return self.reply(dict(problem=reason))
                if action=='personal':
                    if not isinstance(data,dict) or set(data)!={'language'}:
                        return self.reply({},400)
                    accounts.set_language(self.identity['id'],data['language'])
                    self.identity=dict(self.identity,ui_language=data['language'])
                    return self.reply(self.server.core.settings.view())
                if action=='accounts':
                    try:
                        return self.reply(accounts.manage(data,self.identity['id']))
                    except accounts.AccountError as exc:
                        return self.reply(dict(problem=str(exc)))
                if action=='models':
                    if not self.server.core or not isinstance(data,dict):
                        return self.reply({},400)
                    core=self.server.core
                    result=core.registry.run(data,self.identity['id'])
                    if data.get('action') in ('check','test'):
                        core.publisher.checked('model',data.get('id'),not result.get('problem'))
                    return self.reply(result)
                if action=='devices':
                    with LOCK:
                        core=self.server.core
                        if not core:
                            return self.reply({},409)
                        with core.lock:
                            if core.job:
                                return self.reply(dict(problem='busy'))
                            try:
                                inventory=core.direct or Selection(core.store,None)
                                if self.identity['admin']:
                                    if data['action']=='room':
                                        return self.reply(core.voices.room_edit(inventory,data))
                                    return self.reply(inventory.manage(data))
                                if data!={'action':'list'}:
                                    return self.reply({},403)
                                view=inventory.view()
                                control=self.identity['devices']=='control'
                                points=[dict(device=p['device'],name=p['name'],room=p['room'],
                                             function=p['function'],write=control and p['write'],
                                             dim=control and p['dim']) for p in view['points']
                                        if p['device'] and (p['read'] or (control and (p['write'] or p['dim'])))]
                                return self.reply(dict(readonly=True,rooms=view['rooms'],points=points))
                            except (Denied,Unclear,KeyError,ValueError,TypeError,AttributeError,OSError):
                                return self.reply(dict(problem='changed'))
                result=accounts.authenticate(action,data,self.client_address[0])
                if isinstance(result,str):
                    return self.reply(dict(error=result),429 if result=='slow' else 403)
                if 'key' in result:
                    accounts.logout(self.headers)
                    self.send_response(200)
                    self.send_header('Set-Cookie','__Host-james='+result['key']+'; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=43200')
                    self.send_header('Cache-Control','no-store')
                    self.send_header('Content-Type','application/json')
                    self.send_header('Content-Length','2')
                    self.end_headers()
                    return self.wfile.write(b'{}')
                return self.reply({})
            except (TypeError,ValueError,AttributeError,KeyError,OverflowError):
                return self.reply(dict(error='input'),400)
        if self.path!='/api/setup':
            if not self.server.core:
                return self.reply({},409)
            token=actor.set(self.identity['id'])
            try:
                return super().do_POST()
            finally:
                actor.reset(token)
        if not self.allowed() or self.headers.get_content_type()!='application/json' or 'Transfer-Encoding' in self.headers:
            return self.reply({},403)
        with LOCK:
            if CONFIG.exists():
                return self.reply({},409)
            try:
                size=int(self.headers.get('Content-Length',0))
                if not 0<size<=65536:
                    raise ValueError()
                data=json.loads(self.rfile.read(size))
                cfg=dict(language=data['language'],name=data['name'].strip(),zone=data['zone'])
                from zoneinfo import ZoneInfo
                ZoneInfo(cfg['zone'])
                if not cfg['name'] or not cfg['name'].isprintable() or cfg['language'] not in ('de','en'):
                    raise ValueError()
                if data['db']=='pg':
                    db={k:data[k] for k in ('host','port','user','database','password')}
                    db['ca']=certificate(data.get('pem','').strip(),'pg')
                    pg.check(db)
                    cfg['pg']=db
                elif data['db']=='sqlite':
                    with sqlite3.connect(ROOT/'local.sqlite') as c:
                        if c.execute('PRAGMA integrity_check').fetchone()[0]!='ok':
                            raise ValueError()
                        c.execute('BEGIN IMMEDIATE')
                        c.execute('CREATE TABLE install_check(v INTEGER)')
                        c.execute('ROLLBACK')
                else:
                    raise ValueError()
                if data.get('apply') is True:
                    open_core(self.server,cfg)
                    save(CONFIG,cfg)
                self.reply(dict(ok=True))
            except Exception as e:
                reason='input'
                if isinstance(e,PermissionError) or getattr(e,'sqlstate',None)=='42501':
                    reason='denied'
                elif isinstance(e,ssl.SSLError) or 'certificate' in str(e).lower():
                    reason='tls'
                elif type(e).__module__.startswith('psycopg'):
                    reason='pgerror'
                elif isinstance(e,sqlite3.Error):
                    reason='sqliteerror'
                self.reply(dict(error=reason))

if __name__=='__main__':
    os.umask(0o077)
    authority=Path('/etc/james-core/address').read_text().strip()
    import errno,time
    for attempt in range(60):
        try:
            server=ThreadingHTTPServer((authority,8443),Web)
            break
        except OSError as exc:
            if exc.errno!=errno.EADDRNOTAVAIL or attempt==59:
                raise
            time.sleep(1)
    server.authority=authority+':8443'
    # A missing identity store must never trigger provisioning.
    server.lab_token=None
    server.members={}
    server.core=None
    if CONFIG.exists():
        open_core(server,load(CONFIG))
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain('/etc/james-core/server.crt','/etc/james-core/server.key')
    server.socket=ctx.wrap_socket(server.socket,server_side=True)
    server.serve_forever()
