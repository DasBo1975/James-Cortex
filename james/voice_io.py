"""Local speech adapters. No assistant, device commands or persistent audio here."""
import http.client
import io
import os
import ssl
from pathlib import Path
import json
import time
import wave
from contextlib import contextmanager
from urllib.parse import urlsplit
from . import connection_tls
from .model_transport import LocalTarget

PCM=dict(rate=16000,width=2,channels=1)
MAX=16*1024*1024


def address(url):
    u=urlsplit(url)
    if (u.scheme not in ('https','wyoming') or not u.hostname or not u.port
            or u.username is not None or u.path not in ('','/') or u.query or u.fragment):
        raise ValueError()
    return f'{u.scheme}://{u.hostname}:{u.port}'


def speech_context(item):
    # The operator binding is outside the editable voice configuration.
    bound=os.environ.get('JAMES_TTS_CREDENTIAL_ENDPOINT')
    if bound and bound==item['url'] and bound.startswith('https://'):
        folder=Path(os.environ['CREDENTIALS_DIRECTORY'])
        ctx=ssl.create_default_context(cafile=str(folder/'tts-peer.pem'))
        ctx.load_cert_chain(folder/'tts.pem',folder/'tts.key',password=b'')
        return ctx
    return connection_tls.context(item['tls'])


def api(item,path,data=None,timeout=4):
    conn=LocalTarget(item['url']).connect(timeout,speech_context(item))
    try:
        conn.request('POST' if data else 'GET','/v1/'+path,json.dumps(data) if data else None,
                     {'Content-Type':'application/json'})
        r=conn.getresponse()
        if r.status in (401,403):
            raise PermissionError()
        if r.status!=200:
            raise ValueError()
        raw=r.read(MAX+1)
        if len(raw)>MAX:
            raise ValueError()
        return raw if data else json.loads(raw)
    finally:
        conn.close()


@contextmanager
def channel(url,timeout):
    conn=LocalTarget(url.replace('wyoming://','http://')).connect(timeout)
    try:
        conn.connect()
        with conn.sock.makefile('rb') as r:
            def send(kind,data=None,payload=b''):
                header={'type':kind,'data':data or {},'payload_length':len(payload)}
                conn.sock.sendall(json.dumps(header).encode()+b'\n'+payload)

            def events():
                left=MAX
                deadline=time.monotonic()+timeout
                while left>0 and time.monotonic()<deadline:
                    line=r.readline(65537)
                    if not line or len(line)>65536:
                        raise ValueError()
                    h=json.loads(line)
                    a,b=h.get('data_length',0),h.get('payload_length',0)
                    if min(a,b)<0 or a+b>left:
                        raise ValueError()
                    left-=len(line)+a+b
                    data=h.get('data') or {}
                    if a:
                        data.update(json.loads(r.read(a)))
                    chunk=r.read(b)
                    if len(chunk)!=b or h['type']=='error':
                        raise ValueError()
                    if h['type']=='ping':
                        send('pong')
                    else:
                        yield h['type'],data,chunk
                raise TimeoutError()
            yield send,events()
    finally:
        conn.close()


def probe(item,timeout=4):
    if item['url'].startswith('https:'):
        health=api(item,'health',timeout=timeout)
        if health.get('model')!='supertonic-3' or health.get('status')!='ok':
            raise ValueError()
        spec=api(item,'capabilities',timeout=timeout)
        voices=[v['name'] for v in api(item,'styles',timeout=timeout)['styles'] if v['kind']=='builtin']
        if not voices or not spec['languages']:
            raise ValueError()
        return {'tts':dict(engine='supertonic',models=dict.fromkeys(voices,spec['languages']),
                           params=spec['params'])}
    with channel(item['url'],timeout) as (send,events):
        send('describe')
        kind,info,_=next(events)
        if kind!='info':
            raise ValueError()
        specs={}
        for role,field,child in [('stt','asr','models'),('tts','tts','voices')]:
            models={m['name']:m.get('languages') or ['auto'] for p in info.get(field,[])
                    if p.get('installed',True) for m in p[child] if m.get('installed',True)}
            if models:
                specs[role]=dict(engine='wyoming',models=models,params={})
        if info.get('satellite'):
            specs['satellite']=dict(engine='wyoming',models={},params={})
        if not specs:
            raise ValueError()
        return specs


def transmit(send,fmt,pcm):
    send('audio-start',fmt)
    for n in range(0,len(pcm),3200):
        send('audio-chunk',fmt,pcm[n:n+3200])
    send('audio-stop')


def transcribe(service,pcm):
    with channel(service['url'],45) as (send,events):
        data={'name':service['voice']}
        if service['lang']!='auto':
            data['language']=service['lang']
        send('transcribe',data)
        transmit(send,PCM,pcm)
        for kind,data,_ in events:
            if kind=='transcript':
                return data['text'].strip()


def render(service,text):
    if service['spec']['engine']=='supertonic':
        args=dict(service['params'],voice=service['voice'],lang=service['lang'],
                  text=text.strip().translate(str.maketrans('„“”','"""')),response_format='wav')
        raw=api(service,'tts',args,45)
    else:
        with channel(service['url'],45) as (send,events):
            send('synthesize',{'text':text,'voice':{'name':service['voice']}})
            buf=io.BytesIO()
            with wave.open(buf,'wb') as wav:
                for kind,data,chunk in events:
                    if kind=='audio-start':
                        wav.setparams((data['channels'],data['width'],data['rate'],0,'NONE',''))
                    elif kind=='audio-chunk':
                        wav.writeframesraw(chunk)
                    elif kind=='audio-stop':
                        break
            raw=buf.getvalue()
    with wave.open(io.BytesIO(raw)) as w:
        if not w.getnframes() or len(w.readframes(w.getnframes()))!=w.getnframes()*w.getsampwidth()*w.getnchannels():
            raise ValueError()
    return raw


def capture(sat):
    # Only a one-shot, user initiated pipeline. No permanent listening.
    with channel(sat['url'],30) as (send,events):
        send('run-satellite')
        send('run-pipeline',dict(start_stage='asr',end_stage='asr',restart_on_end=False))
        pcm=bytearray()
        for kind,data,chunk in events:
            if kind=='audio-chunk':
                if any(data.get(k)!=v for k,v in PCM.items()):
                    raise ValueError()
                pcm.extend(chunk)
                if len(pcm)>960000:
                    raise ValueError()
            elif kind in ('audio-stop','streaming-stopped') and pcm:
                send('pause-satellite')
                return bytes(pcm)


def play(sat,raw):
    with wave.open(io.BytesIO(raw)) as wav, channel(sat['url'],60) as (send,events):
        fmt=dict(rate=wav.getframerate(),channels=wav.getnchannels(),width=wav.getsampwidth())
        transmit(send,fmt,wav.readframes(wav.getnframes()))
        for kind,_,_ in events:
            if kind=='played':
                return
