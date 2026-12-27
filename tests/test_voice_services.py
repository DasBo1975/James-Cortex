import base64
import io
import json
from pathlib import Path
import socketserver
import tempfile
import threading
import unittest
from unittest.mock import patch
import wave
from james import voices, voice_io, connection_tls, store


class AudioPeer(socketserver.StreamRequestHandler):
    def send(self,typ,data=None,chunk=b''):
        raw=json.dumps(data or {}).encode()
        self.wfile.write(json.dumps(dict(type=typ,data_length=len(raw),payload_length=len(chunk))).encode()+b'\n'+raw+chunk)

    def handle(self):
        action=None
        while raw:=self.rfile.readline():
            msg=json.loads(raw)
            self.rfile.read(msg.get('payload_length',0))
            kind=msg['type']
            if kind=='describe':
                self.send('info',dict(asr=[dict(models=[dict(name='whisper',languages=['de','en'])])],
                    tts=[dict(voices=[dict(name='speaker',languages=['de'])])],satellite=dict(name='demo')))
                return
            if kind in ('synthesize','run-pipeline'):
                self.send('audio-start',voice_io.PCM)
                self.send('audio-chunk',voice_io.PCM,b'\0'*3200)
                self.send('audio-stop')
                if kind=='run-pipeline':
                    self.rfile.readline()
                return
            if kind=='transcribe':
                action=kind
            if kind=='audio-stop':
                if action:
                    self.send('transcript',dict(text='Demo'))
                else:
                    self.send('played')
                return


class VoiceTests(unittest.TestCase):
    def test_isolation(self):
        material=connection_tls.binding(None,'https://one',{'key':'PRIVATE KEY-----','cert':'-----BEGIN CERTIFICATE-----'})
        self.assertFalse(connection_tls.binding(material,'https://two',{})['key'])
        with self.assertRaises(ValueError):
            connection_tls.binding(material,'https://one',{'key':'unpaired'})
        with self.assertRaises(ValueError):
            voice_io.address('https://user:password@localhost:443')

    def test_traffic(self):
        with socketserver.ThreadingTCPServer(('127.0.0.1',0),AudioPeer) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                url='wyoming://127.0.0.1:'+str(server.server_address[1])
                with tempfile.TemporaryDirectory() as d:
                    directory=Path(d)
                    db=store.Store(directory/'test.db')
                    manager=voices.Voices(directory/'voice.json',lambda:['Room'])
                    def run(action,admin=True,**kw):
                        return manager.manage(dict(kw,action=action),1,admin,db)
                    for role,name in [('stt','whisper'),('tts','speaker')]:
                        row=run('save',role=role,name=name,voice=name,url=url,lang='de',params={})['items'][-1]
                        run('default',id=row['id'],role=role)
                    settings=dict(role='satellite',name='Client',url=url,enabled=True,room='Room',volume=1)
                    key=run('save',**settings)['items'][-1]['id']
                    with self.assertRaises(PermissionError):
                        run('recognize',False,id=key)
                    self.assertEqual('Demo',run('recognize',id=key)['text'])
                    self.assertFalse(run('speaker',id=key,text='test')['wav'])
                    self.assertFalse(db.chats())
                    settings['url']=''
                    run('save',id=key,**settings)
                    self.assertEqual('Demo',run('recognize',False,id=key,pcm='AAA=')['text'])
                    sat=manager.assign(db,key,False)
                    turn='0'*32
                    db.begin(None,'','Demo',turn,sat)
                    db.finish(turn,'Reply','done',dict(voice=dict(source=key)))
                    result=run('speak',False,id=key,turn=turn)
                    with wave.open(io.BytesIO(base64.b64decode(result['wav']))) as f:
                        self.assertEqual(f.getnframes(),1600)
                    self.assertEqual(run('logs',False)['items'][0]['voice']['speaker'],'speaker')
                    with self.assertRaises(PermissionError):
                        run('remove',False,id=key)
                    run('save',id=key,**dict(settings,enabled=False))
                    with self.assertRaises(PermissionError):
                        manager.assign(db,key,True)
                    self.assertEqual(voices.Voices(manager.path,lambda:[]).cfg,manager.cfg)
            finally:
                server.shutdown()

    def test_supertonic(self):
        spec=dict(languages=['de'],params=dict(speed=[.7,2,.01,1]))
        responses=[dict(status='ok',model='supertonic-3'),spec,dict(styles=[dict(name='M5',kind='builtin')])]
        with patch.object(voice_io,'api',side_effect=responses):
            result=voices.selected(dict(url='https://localhost:7788',role='tts',voice='M5',lang='de',params={'speed':1}))
            self.assertEqual(result['spec']['engine'],'supertonic')
