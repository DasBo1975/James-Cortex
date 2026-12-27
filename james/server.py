"""Private James Cortex backend. Nginx enforces TLS, network policy and sessions."""
from .site import VALUES, ACCOUNT, OWNER
import http.client
import json
import os
import re
import sqlite3
import socketserver
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from . import VERSION, devices, speech, memory, learning, progress
from .core import Core, Busy
from .store import Store
from .profile import Conflict, ProfileError
from .hub import Hub, Denied

STATIC = Path(__file__).with_name('web')
ASSETS = {'/': ('index.html', 'text/html'), '/app.js': ('app.js', 'text/javascript'),
          '/style.css': ('style.css', 'text/css')}


def encode(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False).encode()


class Handler(BaseHTTPRequestHandler):
    server_version = 'James'
    sys_version = ''

    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(20)
        self.started = False

    def headers_for(self, code, mime, size=None):
        self.started = True
        self.send_response(code)
        self.send_header('Content-Type', mime if mime=='audio/wav' else mime + '; charset=utf-8')
        if size is not None:
            self.send_header('Content-Length',str(size))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; base-uri 'none'; media-src 'self' blob:; "
                         "frame-ancestors 'none'; object-src 'none'; form-action 'none'")
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.end_headers()

    def reply(self, value, code=200):
        if not self.started:
            body=encode(value)
            self.headers_for(code, 'application/json',len(body))
            self.wfile.write(body)

    def event(self, obj):
        if not self.started:
            self.headers_for(200, 'application/x-ndjson')
        self.wfile.write(encode(obj) + b'\n')

    def allowed(self):
        host = self.headers.get('Host')
        if getattr(self.server, 'private', False):
            authority = self.server.core.cfg.get('authority',VALUES.get('authority',''))
            origin = 'https://'+authority
            return (bool(authority) and host == authority
                    and self.headers.get('Origin', '' if self.command == 'POST' else origin) == origin
                    and self.headers.get('Sec-Fetch-Site', 'none') in ('same-origin', 'none'))
        port = self.server.server_port
        if host not in (f'127.0.0.1:{port}', f'localhost:{port}'):
            return False
        if hasattr(self.server,'lab_token'):
            if self.path not in ASSETS and not secrets.compare_digest(
                    self.headers.get('Authorization',''), 'Bearer '+self.server.lab_token):
                return False
        return (self.headers.get('Origin', 'http://' + host) == 'http://' + host
                and self.headers.get('Sec-Fetch-Site', 'none') in ('same-origin', 'none'))

    def do_GET(self):
        if not self.allowed():
            return self.reply({}, 403)
        core = self.server.core
        if self.path=='/api/example':
            point=dict(name='Leuchte',role='switch.light',type='boolean',writable=True,
                       function='Zustand',article='die')
            return self.reply(dict(answer=devices.describe(point,dict(wert=False))))
        if self.path == '/api/settings':
            if not (hasattr(self.server,'lab_token') or (getattr(self.server,'private',False)
                    and ACCOUNT and self.headers.get('X-James-Account')==ACCOUNT)):
                return self.reply({},403)
            return self.reply(core.settings.view())
        profile = re.fullmatch(r'/api/profile(?:/([1-9][0-9]{0,12}))?', self.path)
        if profile:
            try:
                version = profile[1]
                return self.reply(core.profile.view(int(version) if version else None))
            except ValueError:
                return self.reply({}, 404)
            except (ProfileError, OSError):
                return self.reply(dict(error='Profil nicht lesbar.'), 503)
        if self.path in ASSETS:
            name, mime = ASSETS[self.path]
            body=(STATIC/name).read_bytes()
            self.headers_for(200, mime,len(body))
            return self.wfile.write(body)
        if self.path == '/api/speech':
            if hasattr(self.server,'lab_token'):
                return self.reply({},403)
            return self.reply(speech.view(core.store))
        if self.path == '/api/voice-diagnostics':
            try:
                rows=core.store.voice_diagnostics()
                voices=getattr(core,'voices',None)
                if voices and voices.bridge and getattr(self,'identity',None) and self.identity['admin']:
                    for key,row in voices.cfg['items'].items():
                        if row.get('serial'):
                            rows.extend(voices.bridge.diagnostics(key,row))
                rows.sort(key=lambda r:r.get('received') or r.get('started') or 0,reverse=True)
                return self.reply({'items':rows})
            except sqlite3.Error:
                return self.reply(dict(error='Sprachdiagnose ist nicht verfügbar.'),503)
        if self.path == '/api/info':
            from .i18n import strings
            manager=hasattr(self.server,'broker') and getattr(self,'identity',{'admin':True})['admin']
            member=hasattr(self,'identity') and not self.identity['admin']
            models = [{k: m.get(k) for k in ('id', 'label', 'context', 'max_output', 'initial')}
                      for m in core.models.values() if not member or m['id']==core.registry.config['default']]
            return self.reply(dict(version=VERSION, models=models, chats=[dict(c,version=str(c['updated'])) for c in core.store.chats()],
                                   brokerAvailable=manager,sourceManager=bool(manager and core.sources),modelManager=bool(manager and core.registry),
                                   defaultModel=core.registry.config['default'] if core.registry else '',
                                   brokerLabels=strings(core.settings.general.get('language','de'))['broker'] if manager else None,
                                   memory=bool(core.memory), member=member, devices=bool(core.hub or manager or getattr(self,'shared_devices',False)),
                                   operator=getattr(core.memory,'account',ACCOUNT), owner=getattr(core.memory,'author',OWNER),
                                   help=VALUES.get('help','') if getattr(self.server,'private',False) else '',
                                   speech=bool(core.cfg.get('speech',False)), lab=hasattr(self.server,'lab_token')))
        if re.fullmatch('/api/chats/[a-f0-9]{32}', self.path):
            try:
                return self.reply(core.store.get(self.path.split('/')[-1]))
            except KeyError:
                pass
        self.reply({}, 404)

    def satellites(self, data):
        core=self.server.core
        action=data['action']
        if action!='list':
            mac=re.sub('[:-]','',data['mac'].strip().lower())
            name,room=data['name'].strip(),data['room']
            if (action not in ('add','save') or not re.fullmatch('[a-f0-9]{12}',mac)
                    or not name or not name.isprintable()):
                raise ValueError()
            if room and room not in devices.manage(core,{'action':'list'})['rooms']:
                raise ValueError()
            with core.lock:
                if core.job:
                    raise Busy()
                core.store.save_satellite(mac,name,room,action=='add')
            if dict(mac=mac,name=name,room=room) not in core.store.satellites():
                raise ValueError()
        return self.reply(dict(items=core.store.satellites()))

    def audio(self, wav):
        self.headers_for(200, 'audio/wav',len(wav))
        self.wfile.write(wav)

    def voice(self, data):
        core=self.server.core
        sat=core.store.satellite(data['satellite'])
        if not sat:
            return self.reply({},403)
        if set(data)=={'satellite','progress'}:
            return self.reply(progress.current(core,data['progress'],sat['mac']))
        if set(data)=={'satellite','cancel'}:
            with core.lock:
                job=core.job
                if job and job.id==data['cancel'] and job.source==sat['mac']:
                    job.stop()
                    return self.reply({'stopped':True})
            return self.reply({'stopped':False})
        if set(data)=={'satellite','piper'}:
            return self.reply(speech.piper.poll(data['piper']))
        if 'ticket' in data:
            return self.reply(speech.piper.receive(data))
        if set(data)=={'satellite','synthesize'}:
            return self.audio(speech.for_turn(core.store, sat['mac'], data['synthesize']))
        if set(data)=={'satellite','turn','timings'}:
            core.store.record_metrics(sat['mac'],data['turn'],data['timings'])
            return self.reply({'recorded':True})
        if data.get('probe') is True:
            return self.reply({'ready':True,'satellite':sat['mac']})
        if set(data)!={'satellite','turn','question'}:
            return self.reply({},400)
        model=(core.registry.config['default'] or '') if core.registry else (sat['model'] if sat['model'] in core.models else next(iter(core.models),''))
        request=dict(chat=sat['chat'],turn=data['turn'],question=data['question'],
                     model=model,limit=core.models[model]['max_output'] if model else None)
        parts=[]
        def consume(event):
            if 'delta' in event:
                parts.append(event['delta'])
            if 'state' in event:
                stats=event['stats']
                self.reply(dict(turn=request['turn'],state=event['state'],answer=''.join(parts),
                                speech=core.bridge_profile() if hasattr(core,'bridge_profile') else speech.saved(core.store), route=stats.get('route'),visible_ms=stats.get('visible_ms')))
        core.ask(request,consume,satellite=sat)

    def do_POST(self):
        voice=(getattr(self.server,'private',False) and self.path=='/v1/voice-turn'
               and self.headers.get('Host')=='james-voice.internal')
        if ((not voice and not self.allowed()) or self.headers.get_content_type() != 'application/json'
                or 'Transfer-Encoding' in self.headers):
            return self.reply({}, 403)
        try:
            n = int(self.headers['Content-Length'])
            if not 0 < n <= 131072:
                return self.reply({}, 413)
            data = json.loads(self.rfile.read(n))
            if not isinstance(data, dict):
                raise ValueError()
            if voice:
                return self.voice(data)
            if self.path=='/api/broker' and hasattr(self.server,'lab_token') and hasattr(self.server,'broker'):
                return self.reply(self.server.broker.run(data))
            if hasattr(self.server,'lab_token') and self.path not in {
                    '/api/memory','/api/settings','/api/check','/api/profile','/api/ask','/api/stop','/api/progress'}:
                return self.reply({},403)
            account = (getattr(self.server, 'private', False) and
                       ACCOUNT and self.headers.get('X-James-Account') == ACCOUNT)
            if self.path in ('/api/settings','/api/check'):
                if not (account or hasattr(self.server,'lab_token')):
                    return self.reply({},403)
                settings=self.server.core.settings
                if self.path=='/api/check':
                    settings.check(data['key'])
                else:
                    settings.save(data)
                return self.reply(settings.view())
            if getattr(self,'identity',None) and self.server.core.memory:
                account=True
            if self.path == '/api/memory':
                if not account:
                    return self.reply({},403)
                if not self.server.core.memory:
                    return self.reply(dict(error='Gedächtnis nicht verbunden.'),503)
                try:
                    if data.get('action') in ('rules','save_rules'):
                        result=learning.policy(self.server.core.store,data if data['action']=='save_rules' else None)
                        return self.reply(dict(result,fallback=getattr(self.server.core.memory,'author',OWNER)))
                    if data.get('action')=='evidence':
                        entry=self.server.core.memory.manage(dict(action='detail',id=data['id']))
                        meta=entry['metadata']
                        if meta['revision']!=data['revision'] or not learning.allowed(meta,learning.policy(self.server.core.store)['rules']):
                            return self.reply({},404)
                        return self.reply(dict(text=entry['text']))
                    from copy import copy
                    library=copy(self.server.core.memory)
                    if getattr(self,'identity',None):
                        library.admin=bool(self.identity['admin'])
                    result=library.manage(data)
                    if data.get('action')=='detail':
                        learning.provenance(self.server.core.store,result,getattr(library,'account',ACCOUNT))
                    return self.reply(result)
                except memory.Problem as exc:
                    if exc.status==403:
                        return self.reply({},403)
                    if exc.status in (409,404):
                        return self.reply(dict(error='Eintrag zwischenzeitlich geändert oder entfernt. Bitte neu laden.'),409)
                    return self.reply(dict(error='Kein gesichertes Ergebnis. Bitte vor einer erneuten Änderung neu laden.'),503)
            if self.path == '/api/speech':
                result = speech.apply(self.server.core.store, data)
                if data['action'] in ('save','reset'):
                    progress.warm(self.server.core.store)
                return self.audio(result) if isinstance(result,bytes) else self.reply(result)
            if self.path=='/api/progress':
                if not account and not getattr(self,'identity',None):
                    return self.reply({},403)
                return self.reply(progress.current(self.server.core,data['turn'],data.get('source'),browser=True))
            if self.path == '/api/satellites':
                try:
                    return self.satellites(data)
                except devices.ERRORS:
                    return self.reply(dict(error='Kennung, Name und Raum prüfen.'),400)
            if self.path == '/api/devices':
                try:
                    return self.reply(devices.manage(self.server.core,data))
                except devices.ERRORS:
                    return self.reply(dict(error='Stand nicht bestätigt. Bitte die Geräte neu öffnen und prüfen.'),503)
            if self.path == '/api/profile':
                try:
                    return self.reply(self.server.core.profile.save(data))
                except Conflict:
                    return self.reply(dict(error='Profil wurde geändert. Bitte neu öffnen.'), 409)
                except ValueError:
                    return self.reply(dict(error='Dateien, Sonderzeichen und Größenlimit prüfen.'), 400)
            if self.path == '/api/stop':
                return self.reply(dict(stopped=self.server.core.stop(data['turn'])))
            if self.path == '/api/ask':
                if hasattr(self,'identity') and not self.identity['admin']:
                    core=self.server.core
                    chosen=core.registry.config['default'] or ''
                    if (data.get('model') or '')!=chosen:
                        return self.reply({},403)
                    if chosen:
                        profile=core.models[chosen]
                        data['limit']=profile.get('initial') or profile['max_output']
                if data.get('voice') and hasattr(self.server.core,'voices'):
                    core=self.server.core
                    v=data['voice']
                    sat=core.voices.assign(core.store,v['id'],self.identity['admin'])
                    sat['stt']=int(v['ms'])
                    sat['recognizer']=str(v['model'])[:120]
                    return core.ask(data,self.event,satellite=sat)
                return self.server.core.ask(data, self.event, account=bool(account))
            self.reply({}, 404)
        except (speech.Unavailable, http.client.HTTPException):
            self.reply(dict(error='Sprachdienst beschäftigt oder nicht erreichbar.'), 503)
        except Busy:
            self.reply(dict(error='Ein Gespräch läuft bereits.'), 409)
        except (ProfileError, OSError):
            self.reply(dict(error='Profil oder Dienst nicht verfügbar.'), 503)
        except sqlite3.IntegrityError:
            self.reply(dict(error='Doppelte Anfrage.'), 409)
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            self.reply(dict(error='Eingabe, Gespräch oder Kontextbudget prüfen.'), 400)
        except sqlite3.Error:
            self.reply(dict(error='Verlauf nicht verfügbar.'), 503)


def serve(core, port=8409):
    httpd = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    httpd.core = core
    return httpd


def private_server(core):
    endpoint = Path('/run/james-core/http.sock')
    if endpoint.is_socket():
        endpoint.unlink()
    server = socketserver.ThreadingUnixStreamServer(str(endpoint), Handler)
    server.private = True
    endpoint.chmod(0o660)
    server.core = core
    return server


def configured_core(store):
    """Use the service's own credential loader for the live or isolated store."""
    credentials = Path(os.environ['CREDENTIALS_DIRECTORY'])
    config = json.loads((credentials/'config.json').read_text(encoding='utf-8'))
    secret = (credentials/'router-key').read_text().strip() if config.get('models') and (credentials/'router-key').is_file() else ''
    config.setdefault('speech',(credentials/'tts-peer.pem').is_file())
    config.setdefault('selection',(credentials/'office-sign').is_file())
    def hub(job):
        if not (credentials/'hub-key').exists():
            raise Denied()
        return Hub(credentials,job,config.get('hub',{}))
    core = Core(store, config, secret, hub if (credentials/'hub-key').is_file() else None)
    if ACCOUNT and OWNER and (credentials/'memory-recall').exists():
        core.memory = memory.Memory(credentials,config.get('memory',{}))
    if config.get('simple'):
        if core.hub or core.models:
            raise ValueError('Eigenständiges M0-Profil getrennt verwenden')
        from .direct import Simple
        from .selection import Selection
        spec=config['simple']
        api=Simple(spec['host'],spec['port'],spec['user'],(credentials/'simple-password').read_text().strip(),
                   spec['category'],str(credentials/'simple-ca') if (credentials/'simple-ca').exists() else None)
        core.direct=Selection(store,api)
        core.settings.broker(api)
    core.settings.integrations(core)
    return core


if __name__ == '__main__':
    os.umask(0o077)
    with private_server(configured_core(Store('/var/lib/james-core/chats.sqlite'))) as server:
        progress.warm(server.core.store)
        server.serve_forever()
