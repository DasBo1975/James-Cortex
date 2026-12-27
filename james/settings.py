"""Deployment belongs to the operator. Browser-editable preferences contain no secrets."""
from .site import VALUES
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from contextlib import closing
import json
import sqlite3
import ssl
import threading
from .i18n import strings
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

local_zone = ContextVar('timezone', default=VALUES.get('zone','UTC'))


class Settings:
    def __init__(self,store,cfg):
        self.store=store
        self.lock=threading.Lock()
        self.general=dict(name='James',zone=cfg.get('timezone',VALUES.get('zone','UTC')),language='de')
        self.checks={}
        self.last={}
        self.register('db','Lokale Datenbank · SQLite',self.database)
        with store.db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS preferences (id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL)')
            row=db.execute('SELECT body FROM preferences WHERE id=1').fetchone()
            if row:
                self.general=json.loads(row[0])

    def save(self,data):
        if set(data)!={'name','zone','language'} or data['language'] not in ('de','en'):
            raise ValueError()
        name=data['name'].strip()
        if not name or not name.isprintable():
            raise ValueError()
        try:
            ZoneInfo(data['zone'])
        except ZoneInfoNotFoundError:
            raise ValueError() from None
        new=dict(data,name=name)
        with self.lock:
            with self.store.db() as db:
                db.execute('INSERT INTO preferences VALUES(1,?) ON CONFLICT(id) DO UPDATE SET body=excluded.body',
                           (json.dumps(new),))
            if self.general['language']!=new['language']:
                self.last.clear()
            self.general=new
        return new

    def database(self,steps):
        ui=strings(self.general['language'])['ui']
        with closing(sqlite3.connect(Path(self.store.path).resolve().as_uri()+'?mode=ro',uri=True)) as db:
            with db:
                steps.append(ui['file'])
                for table in ('chats','turns','preferences','satellites','voice_metrics','speech_settings'):
                    db.execute('SELECT 1 FROM '+table+' LIMIT 1')
                steps.append(ui['tables'])
                db.execute('SELECT id,title,model,updated FROM chats LIMIT 0')
                db.execute('SELECT id,chat,question,answer,stats FROM turns LIMIT 0')
                steps.append(ui['columns'])
        steps.append(ui['readonly'])
        return 'ready'

    def register(self,key,label,probe):
        self.checks[key]=(label,probe)

    def check(self,key):
        labels=strings(self.general['language'])
        t=labels['broker']
        label,probe=self.checks[key]
        steps=[]
        try:
            state=probe(steps) if probe else 'off'
        except Exception as exc:
            # Never include transport or driver messages with connection data.
            from .hub import Denied
            from .direct import AuthenticationFailed
            state='error'
            if isinstance(exc,ssl.SSLError):
                steps.append(t['tls'])
            elif isinstance(exc,AuthenticationFailed):
                steps.append(t['auth'])
            elif isinstance(exc,Denied):
                steps.append(t['anonymous'] if str(exc)=='Anonymer Zugriff möglich' else t['denied'])
            elif isinstance(exc,sqlite3.Error):
                steps.append(labels['ui']['dbError'])
            elif isinstance(exc,OSError):
                steps.append(t['network'])
            else:
                steps.append(t['unsuitable'] if key=='io' else t['format'])
        if self.checks.get(key)!=(label,probe):
            return
        self.last[key]=dict(state=state,steps=steps,at=datetime.now(timezone.utc).isoformat())

    def view(self):
        items=[]
        for key,(label,probe) in list(self.checks.items()):
            if key=="db" and label!="PostgreSQL":
                label=strings(self.general["language"])["ui"]["dbLabel"]
            items.append(dict(key=key,label=label,**self.last.get(key,dict(
                state='pending' if probe else 'off',steps=[],at=None))))
        return dict(general=self.general,items=items,labels=strings(self.general['language']))

    def broker(self,api):
        def probe(steps):
            t=strings(self.general['language'])['broker']
            if api.category not in api.categories():
                steps.append(t['missing'])
                return 'error'
            steps.extend([t['secure' if api.scheme=='https' else 'plain'],t['verified' if api.auth else 'anonOK'],t['found']])
            points=api.snapshot()
            steps.append(t['count'].format(count=len(points)))
            if not points:
                steps.append(t['empty'])
                return 'pending'
            for name in points:
                if api.state(name)['ack'] is not True:
                    steps.append(t['ack'])
                    return 'pending'
            steps.append(t['checked'])
            if hasattr(api,'changes'):
                steps.append(strings(self.general['language'])['ui']['ev']+' · '+str(api.changes))
            return 'ready'
        self.register('io','ioBroker · '+api.category,probe)

    def integrations(self,core):
        from . import speech, devices
        from .inference import Job
        from .model_transport import open_model,release
        def catalog(steps):
            names=core.hub(Job('diagnostic')).catalog()
            steps.append(f'Katalog gelesen · {len(names)} lesbare Definitionen')
            return 'ready'
        def inventory(steps):
            hub=core.hub(Job('diagnostic'))
            hub.catalog()
            data=devices.invoke(hub,'catalog')
            steps.append(f"Auswahl gelesen · {len(data['points'])} Punkte")
            steps.append('Keine Livewerte oder Schreibrechte geprüft')
            return 'pending'
        def memory(steps):
            core.memory.call('manage','GET','/entries?offset=0&legacy=0')
            steps.append('Verwaltung lesbar · keine Inhalte in der Diagnose')
            return 'ready'
        def tts(steps):
            info=speech.supertonic()
            steps.append(f"{len(info['voices'])} Stimmen verfügbar · keine Ausgabe")
            return 'ready'
        def bridge(steps):
            if not speech.piper.online():
                steps.append('Kein aktueller Kontakt · Sprachbrücke prüfen')
                return 'error'
            steps.append('Piper-Katalog aktuell · keine Wiedergabe ausgelöst')
            steps.append('Whisper und Satelliten nicht akustisch geprüft')
            return 'pending'
        def model(steps):
            url,conn=open_model(core.cfg['endpoint'])
            try:
                headers={'Authorization':'Bearer '+core.key} if core.key else {}
                conn.request('GET',url.path.rsplit('/',2)[0]+'/models',headers=headers)
                response=conn.getresponse()
                if response.status!=200:
                    steps.append('Modellliste nicht abrufbar · HTTP '+str(response.status))
                    return 'error' if response.status in (401,403) else 'pending'
                ids={m['id'] for m in json.load(response)['data']}
                steps.append('Server erreichbar · Modellliste gelesen')
                if not any(m.get('upstream') in ids for m in core.models.values()):
                    steps.append('Konfiguriertes Modell nicht in der Liste')
                steps.append('Ladezustand nicht bestätigt · keine Inferenz')
                return 'pending'
            finally:
                release(conn)
        if core.models:
            self.register('model','Modellserver',model)
        if core.hub:
            self.register('hub','MCPHub',catalog)
            if core.cfg.get('selection'):
                self.register('inventory','Geräte über MCPHub',inventory)
        if core.memory:
            self.register('memory','Gedächtnis',memory)
        if core.cfg.get('speech'):
            self.register('speech','Supertonic',tts)
            self.register('voice','Sprachbrücke · Piper',bridge)
        for key in core.cfg.get('disabled',[]):
            labels={'io':'ioBroker','model':'Modellserver','memory':'Gedächtnis','speech':'Supertonic','hub':'MCPHub'}
            if key in labels and key not in self.checks:
                self.register(key,labels[key],None)
