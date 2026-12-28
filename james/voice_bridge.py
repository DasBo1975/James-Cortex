"""Optional inbound James bridge. No listener until explicitly paired."""
import hashlib
import json
import ssl
import threading
import time
from http.server import ThreadingHTTPServer
from types import SimpleNamespace
from . import accounts, speech, voice_io
from .core import Core
from .selection import actor, SatelliteAccess
from .server import Handler
from .store import Store


def accounts_allowed():
    with accounts.db() as db:
        return {r[0]:r[1] for r in db.execute("SELECT id,name FROM users WHERE admin=0 AND status='active'")}


def pin(pem):
    if 'PRIVATE' in pem or pem.count('BEGIN CERTIFICATE')!=1:
        raise ValueError()
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()


class Receiver(Handler):
    def do_GET(self):
        self.reply({},404)

    def do_POST(self):
        try:
            if (self.path!='/v1/voice-turn' or self.headers.get_content_type()!='application/json'
                    or 'Transfer-Encoding' in self.headers or not 0<int(self.headers['Content-Length'])<=131072):
                raise ValueError()
            d=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            bridge=self.server.bridge
            digest=hashlib.sha256(self.connection.getpeercert(binary_form=True)).hexdigest()
            key,row=bridge.resolve(d['satellite'],digest)
            token=actor.set(SatelliteAccess(bridge,key,row))
            try:
                self.server=SimpleNamespace(core=bridge.session(key,row))
                d['satellite']=key
                if d.get('probe') is True:
                    return self.reply(dict(ready=True,satellite=row['serial']))
                if set(d)=={'satellite','synthesize'}:
                    return self.audio(bridge.synthesize(self.server.core,key,d['synthesize']))
                if 'piper' in d or 'ticket' in d:
                    queue=bridge.previews.setdefault(digest,speech.Preview())
                    return self.reply(queue.poll(d['piper']) if 'piper' in d else queue.receive(d))
                self.voice(d)
            finally:
                actor.reset(token)
        except Exception:
            self.reply({},403)


class Listener(ThreadingHTTPServer):
    def get_request(self):
        conn,addr=super().get_request()
        conn.settimeout(4)
        return self.ctx.wrap_socket(conn,server_side=True),addr


class Bridge:
    def __init__(self,core,host):
        self.core,self.host=core,host
        self.server=None
        self.certificates=('/etc/james-core/server.crt','/etc/james-core/server.key')
        self.sessions={}
        self.seen={}
        self.previews={}
        self.lock=threading.RLock()
        self.status='vOff'

    def apply(self,items):
        rows=[r for r in items.values() if r.get('serial') and r['enabled']]
        if not rows:
            if self.server:
                self.server.shutdown()
                self.server.server_close()
                self.server=None
            self.status='vOff'
            return
        port=rows[0]['port']
        if (len({r['serial'] for r in rows})!=len(rows) or any(r['port']!=port for r in rows)
                or self.server and self.server.server_port!=port):
            raise ValueError()
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(*self.certificates)
        ctx.load_verify_locations(cadata='\n'.join(r['peer'] for r in rows))
        ctx.verify_flags|=ssl.VERIFY_X509_PARTIAL_CHAIN
        ctx.verify_mode=ssl.CERT_REQUIRED
        if not self.server:
            server=Listener((self.host,port),Receiver)
            server.bridge=self
            server.ctx=ctx
            self.server=server
            threading.Thread(target=server.serve_forever,daemon=True).start()
        self.server.ctx=ctx
        self.status='vReady'

    def resolve(self,serial,digest):
        for key,row in self.core.voices.cfg['items'].items():
            if row.get('serial') and row['serial']==serial and row['enabled'] and pin(row['peer'])==digest:
                if 'uid' in row and row['uid'] not in accounts_allowed():
                    break
                self.core.voices.satellite(key,True,True)
                self.seen[key]=time.time()
                return key,row
        raise PermissionError()

    def directory(self,key,row):
        return self.core.voices.path.parent/'satellites'/key/str(row.get('uid','channel'))/pin(row['peer'])

    def diagnostics(self,key,row):
        # Do not create a session or change a chat binding for a read-only view.
        path=self.directory(key,row)/'local.sqlite'
        return Store.read_diagnostics(path) if path.is_file() else []

    def session(self,key,row):
        with self.lock:
            identity=(key,row.get('uid'),pin(row['peer']))
            if identity not in self.sessions:
                directory=self.directory(key,row)
                directory.mkdir(mode=0o700,parents=True,exist_ok=True)
                self.sessions[identity]=Core(Store(directory/'local.sqlite'),dict(models=[]),'',profile=self.core.profile)
            core=self.sessions[identity]
            if self.core.memory:
                from .library import Library
                core.memory=Library(self.core.store,None,'')
                core.memory.personal_store=core.store
            core.registry=self.core.registry
            core.settings=self.core.settings
            core.sources=self.core.sources
            core.direct=self.core.direct
            core.publisher=self.core.publisher
            core.voices=self.core.voices
            core.bridge_profile=lambda:row.get('piper') or self.profile()
            core.voices.assign(core.store,key,True,True)
            return core

    def warm(self):
        from . import progress
        if self.server and self.profile():
            item=self.core.voices.default('tts')
            progress.warm(self.core.store,self.profile(),lambda _,text:voice_io.render(item,text))

    def profile(self):
        try:
            tts=self.core.voices.default('tts')
            if tts['spec']['engine']=='supertonic':
                return dict(engine='supertonic',voice=tts['voice'],lang=tts['lang'],**tts['params'])
        except (KeyError,ValueError):
            pass
        return None

    def synthesize(self,core,key,turn):
        with core.store.db() as db:
            row=db.execute("SELECT answer,stats FROM turns WHERE id=? AND state IN ('done','limited')",(turn,)).fetchone()
        if not row or json.loads(row[1])['voice']['source']!=key:
            raise PermissionError()
        return voice_io.render(core.voices.default('tts'),row[0])
