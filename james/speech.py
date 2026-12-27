"""Local TTS. No calls to the assistant, its tools or the STT engine."""
from .site import VALUES
import base64
import http.client
import json
import os
from pathlib import Path
import secrets
import ssl
import threading
import time


class Unavailable(Exception):
    pass


def service(path, request=None):
    creds = Path(os.environ.get('CREDENTIALS_DIRECTORY', '/run/credentials/james-core.service'))
    ctx = ssl.create_default_context(cafile=str(creds/'tts-peer.pem'))
    ctx.load_cert_chain(creds/'tts.pem', creds/'tts.key')
    conn = http.client.HTTPSConnection(os.getenv('JAMES_TTS_HOST',VALUES.get('tts','')), int(os.getenv('JAMES_TTS_PORT','7788')), context=ctx, timeout=30 if request else 3)
    try:
        conn.request('POST' if request else 'GET', '/v1/'+path,
                     json.dumps(request).encode() if request else None, {'Content-Type':'application/json'})
        r = conn.getresponse()
        if r.status != 200:
            raise Unavailable()
        data = r.read()
        if not request:
            return json.loads(data)
        if data[:4] != b'RIFF' or data[8:12] != b'WAVE' or len(data) <= 44:
            raise Unavailable()
        return data
    finally:
        conn.close()


def supertonic():
    health = service('health')
    if health['status'] != 'ok' or health['model'] != 'supertonic-3':
        raise Unavailable()
    config = service('capabilities')
    voices = {s['name']:None for s in service('styles')['styles'] if s['kind']=='builtin'}
    if not voices:
        raise Unavailable()
    return dict(config, voices=voices, default='M1', version=health['version'])


def synthesize(profile, text):
    # The Supertonic 3 index rejects German low opening quotes (U+201E).
    # Normalise typography only at the TTS boundary, including browser previews.
    spoken = text.strip().translate(str.maketrans('„“”', '"""'))
    return service('tts', dict({k:v for k,v in profile.items() if k != 'engine'},
                               text=spoken, response_format='wav'))


class Preview:
    """One disposable Piper preview, delivered via the existing mTLS channel."""
    def __init__(self):
        self.cv = threading.Condition()
        self.seen = 0
        self.catalog = self.job = None

    def online(self):
        with self.cv:
            return self.catalog if time.monotonic() - self.seen < 65 else None

    def poll(self, catalog):
        with self.cv:
            self.catalog = dict(catalog, languages=sorted(set(catalog['voices'].values())))
            self.seen = time.monotonic()
            if self.cv.wait_for(lambda: self.job and not self.sent, timeout=30):
                self.sent = True
                return self.job
            return {}

    def receive(self, data):
        with self.cv:
            if not self.job or self.job['ticket'] != data['ticket'] or self.done:
                raise ValueError()
            if data.get('failed'):
                self.done = True
            else:
                self.wav.extend(base64.b64decode(data['chunk'], validate=True))
                if len(self.wav) > 16*1024*1024:
                    self.wav.clear()
                    self.done = True
                else:
                    self.done = data['last'] is True
            self.cv.notify_all()
            return {'received':True}

    def render(self, profile, text):
        with self.cv:
            if self.job or not self.online():
                raise Unavailable()
            self.job = dict(profile=profile, text=text, ticket=secrets.token_hex(16))
            self.sent = self.done = False
            self.wav = bytearray()
            try:
                self.cv.notify_all()
                if not self.cv.wait_for(lambda: self.done, timeout=30) or self.wav[:4]!=b'RIFF':
                    raise Unavailable()
                return bytes(self.wav)
            finally:
                self.job = self.wav = None


piper = Preview()


def saved(store):
    with store.db() as db:
        row = db.execute('SELECT profile FROM speech_settings WHERE id=1').fetchone()
        return json.loads(row[0]) if row else None


def view(store):
    try:
        st = supertonic()
    except (OSError, http.client.HTTPException, Unavailable, ValueError, KeyError, TypeError):
        st = None
    return dict(active=saved(store), servers=dict(piper=piper.online(), supertonic=st))


def validated(raw, spec):
    if not spec:
        raise Unavailable()
    name, lang = raw['voice'], raw['lang']
    if (name not in spec['voices'] or lang not in spec['languages']
            or spec['voices'][name] not in (None,lang)):
        raise ValueError()
    clean = dict(engine=raw['engine'], voice=name, lang=lang)
    for k, (low, high, step, default) in spec['params'].items():
        value = raw[k]
        if type(value) not in (float,int) or not low <= value <= high:
            raise ValueError()
        if k == 'steps':
            if int(value)!=value:
                raise ValueError()
            value = int(value)
        clean[k] = value
    return clean


def apply(store, data):
    action = data['action']
    if action=='compare_m5':
        # A browser-only listening test. Never add 'na' to persistable profiles.
        if data['lang'] not in ('de','na'):
            raise ValueError()
        spec=supertonic()
        ref=validated(dict(engine='supertonic',voice='M5',lang='de',speed=1.05,
                           steps=8,silence_duration=.3),spec)
        samples={
            'list':'Standby. Backup. Restore. Firmware. Container. Docker. Proxmox. ioBroker. Gateway.',
            'short':'Die Kaffeemaschine ist im Standby.',
            'long':'Die Kaffeemaschine befindet sich im Standby.'}
        return synthesize(dict(ref,lang=data['lang']),samples[data.get('sample','list')])
    profile = None
    if action != 'reset':
        raw = data['profile']
        engine = raw['engine']
        if engine not in ('supertonic','piper'):
            raise ValueError()
        profile = validated(raw, supertonic() if engine=='supertonic' else piper.online())
        if action == 'preview':
            text = data['text'].strip()
            if not 0 < len(text) <= 500:
                raise ValueError()
            return synthesize(profile, text) if engine=='supertonic' else piper.render(profile, text)
        if action != 'save':
            raise ValueError()
    with store.db() as db:
        db.execute('DELETE FROM speech_settings WHERE id=1')
        if profile:
            db.execute('INSERT INTO speech_settings VALUES(1,?)', (json.dumps(profile),))
    return dict(active=saved(store))


def for_turn(store, mac, turn):
    profile = saved(store)
    if not profile or profile['engine'] != 'supertonic':
        raise ValueError()
    with store.db() as db:
        row = db.execute("""SELECT answer FROM turns
            WHERE id=? AND json_extract(stats,'$.voice.source')=?
            AND state IN ('done','limited')""", (turn,mac)).fetchone()
    if not row or not row[0].strip():
        raise ValueError()
    return synthesize(profile,row[0])
