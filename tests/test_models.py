"""Only synthetic catalogue and SSE on loopback. Never contact an installation."""
import json
import tempfile
import threading
import unittest
import uuid
import time
import http.client
import ssl
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from james import model_registry as mr
from james.core import Core
from james.store import Store


class Provider(BaseHTTPRequestHandler):
    def log_message(self,*a):
        pass

    def do_GET(self):
        self.server.requests.append((self.path,self.headers.get('Authorization')))
        if self.headers.get('Authorization')!='Bearer synthetic':
            return self.send_error(401)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({'data':[{'id':'one','object':'model','owned_by':'llamacpp'},{'id':'two','object':'model','owned_by':'llamacpp','status':{'value':'unloaded'}}]}).encode())

    def do_POST(self):
        self.server.requests.append((self.path,self.headers.get('Authorization')))
        payload=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.last=payload
        if payload['model']!='one' or not payload['stream'] or self.headers.get('Authorization')!='Bearer synthetic':
            return self.send_error(400)
        self.send_response(200)
        if self.path=='/api/chat' and payload['options']['num_predict']==32:
            self.end_headers()
            self.wfile.write(b'{"message":{"content":"OK"},"done":true}\n')
            return
        self.send_header('Content-Type','text/event-stream')
        self.end_headers()
        self.wfile.write(b'data: {"choices":[{"delta":{"content":"OK"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n')


class Models(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        self.registry=mr.Registry(root/'models.json')
        self.core=Core(Store(root/'local.sqlite'),dict(models=[],timezone='UTC'),'')
        self.core.registry=self.registry
        self.http=ThreadingHTTPServer(('127.0.0.1',0),Provider)
        self.http.requests=[]
        threading.Thread(target=self.http.serve_forever,daemon=True).start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)
        self.url='http://127.0.0.1:'+str(self.http.server_port)
        self.probe=dict(address=self.url,auth=True,key='synthetic',acceptHttp=True)
        self.rows=[dict(upstream=x,label=x.upper(),context=8192,max_output=512) for x in ('one','two')]

    def send(self,op,**d):
        return self.registry.run(dict(action=op,revision=self.registry.config['revision'],**d),1)

    def test_formats(self):
        self.assertEqual(len(mr.targets('172.17.3.12,192.168.9.4-192.168.9.6')),4)
        self.assertEqual(self.send('probe',**{**self.probe,'address':'http://192.168.1.1:8000'})['problem'],'mSecure')
        self.assertEqual(self.send('probe',**self.probe,api='manual',manual='one')['problem'],'mManualRequired')
        self.assertFalse(self.http.requests)
        result=self.send('probe',**self.probe,api='manual',manual='one',confirm=True)
        self.assertEqual(result['choices'],{'one':'listed'})
        self.assertNotIn('synthetic',json.dumps(result))
        self.assertTrue(mr.trial(dict(address=self.url,key='synthetic',api='ollama'),'one')['tested'])
        self.assertEqual(mr.parse_models({'result':'koboldcpp/example'},'/api/v1/model')[0],'mKobold')
        self.assertIsNone(mr.parse_models({'result':'ok'},'/api/v1/model'))

    def test_access_capabilities(self):
        p=self.registry.path
        access={self.url:dict(allowed=[],observed='snapshot',defaults={'one':{'top_k':40,'key':'hidden'}})}
        p.with_name('model-access.json').write_text(json.dumps(access))
        self.registry=mr.Registry(p)
        r=self.send('probe',**self.probe)
        self.assertEqual(r['options'],[])
        self.assertNotIn('hidden',json.dumps(r))
        self.assertEqual(r['access']['defaults']['one'],{'top_k':40})
        view=self.send('save',ticket=r['ticket'],models=self.rows,name='Example')
        s=view['servers'][0];m=s['models'][0]
        self.assertNotIn('_access',p.read_text())
        self.registry=mr.Registry(p)
        self.assertEqual(self.registry.public()['servers'][0]['options'],[])
        self.assertEqual(self.send('tune',id=s['id'],model=m['id'],profile=dict(m,options={'temperature':1}))['problem'],'mBadOptions')
        self.assertNotIn('problem',self.send('tune',id=s['id'],model=m['id'],profile=dict(m,max_output=4096)))
        self.send('test',id=s['id'],model=m['id'],confirm=True)
        self.assertEqual(set(self.http.last),{'model','messages','max_tokens','stream'})

    def test_expert(self):
        r=self.send('probe',**self.probe)
        view=self.send('save',ticket=r['ticket'],models=self.rows,name='Example')
        s=view['servers'][0]; m=s['models'][0]
        self.send('default',model=m['id'])
        query=dict(id=s['id'],model=m['id'])
        self.send('test',**query,confirm=True)
        self.assertEqual(set(self.http.last),{'model','messages','max_tokens','stream'})
        for opts in ({'top_k':1.5},{'top_p':2},{'model':'other'},{'tools':[]},{'cache_prompt':'false'}):
            self.assertEqual(self.send('tune',**query,profile=dict(m,options=opts))['problem'],'mBadOptions')
        settings=dict(m,initial=256,timeout=90,options={'temperature':0,'top_k':12,'cache_prompt':False,'usage':True})
        updated=self.send('tune',**query,profile=settings)
        self.assertEqual(updated['default'],m['id'])
        self.assertEqual(updated['servers'][0]['models'][1],s['models'][1])
        self.assertEqual(mr.Registry(self.registry.path).profiles[m['id']]['endpoint'].timeout,90)
        self.send('test',**query,confirm=True)
        self.assertEqual(self.http.last['temperature'],0)
        self.assertIs(self.http.last['cache_prompt'],False)
        self.assertTrue(self.http.last['stream_options']['include_usage'])
        self.assertNotIn('usage',self.http.last)
        self.assertRaises(mr.Problem,mr.checked_options,{'api':'openai'},{'options':{'top_k':10}})
        self.send('tune',**query,profile=m)
        self.send('test',**query,confirm=True)
        self.assertNotIn('temperature',self.http.last)

    def test_profiles(self):
        self.assertEqual(self.send('probe',address=self.url)['problem'],'mHttp')
        self.assertEqual(self.send('probe',address=self.url,acceptHttp=True)['problem'],'mAuth')
        r=self.send('probe',**self.probe)
        self.assertEqual(r['choices']['two'],'unloaded')
        self.assertEqual(r['provider'],'mLlama')
        view=self.send('save',ticket=r['ticket'],models=self.rows,name='Example')
        self.assertNotIn('synthetic',json.dumps(view))
        self.assertFalse(view['default'])
        s=view['servers'][0]
        m,n=[x['id'] for x in s['models']]
        diagnostic=self.send('check',id=s['id'])
        self.assertEqual(diagnostic['states'],['listed','unloaded'])
        self.assertEqual(diagnostic['choices'],r['choices'])
        self.send('default',model=m)
        self.assertEqual(mr.Registry(self.registry.path).public()['default'],m)
        self.assertEqual(self.send('test',id=s['id'],model=n,confirm=True)['problem'],'mNotLoaded')
        self.assertTrue(all(path=='/v1/models' for path,_ in self.http.requests))
        self.assertTrue(self.send('test',id=s['id'],model=m,confirm=True)['tested'])
        events=[]
        self.core.ask(dict(chat=None,turn=uuid.uuid4().hex,model=m,question='Hallo',limit=64),events.append)
        self.assertEqual(events[-1]['state'],'done')
        self.assertEqual(events[-1]['stats']['rounds'],1)
        self.assertEqual(sum(p=='/v1/chat/completions?autoload=false' for p,k in self.http.requests),2)
        self.assertNotIn('synthetic',json.dumps(events))
        self.assertEqual(self.send('probe',id=s['id'],address=self.url.replace('127.0.0.1','localhost'),
                                   acceptHttp=True,auth=True)['problem'],'mKey')
        second=self.send('probe',**dict(self.probe,address=self.url.replace('127.0.0.1','localhost')))
        view=self.send('save',ticket=second['ticket'],name='Second',models=self.rows[:1])
        self.assertEqual(len(view['servers']),2)
        self.assertEqual(len(self.core.models),3)
        view=self.send('remove',id=s['id'])
        self.assertFalse(view['default'])
        self.assertEqual(len(self.core.models),1)

    def test_scope(self):
        self.assertEqual(len(mr.targets('192.168.11.0/24')),254)
        self.assertEqual(len(mr.targets('192.168.11.1-192.168.11.4,192.168.11.1')),4)
        for scope in ('192.168.11.0/23','127.0.0.1','169.254.169.254','198.51.100.10','192.168.11.5-192.168.11.3'):
            self.assertEqual(self.send('discover',network=scope,scheme='both',typical=True)['problem'],'mScope')
        self.assertEqual(self.send('discover',network='192.168.11.1',scheme='both',ports='0')['problem'],'mPorts')
        self.assertEqual(len(mr.search_ports(dict(typical=True,ports='8080,9090'))),7)
        self.assertEqual(self.send('probe',address='https://203.0.113.1:8080')['problem'],'mLocal')

    def test_discovery(self):
        def loopback(*args):
            return http.client.HTTPConnection('127.0.0.1',self.http.server_port,timeout=1)
        with patch.object(mr.LocalTarget,'connect',loopback):
            result=self.send('discover',network='192.168.11.1-192.168.11.3',scheme='http',ports='4321')
            for _ in range(100):
                if result['state']!='running':
                    break
                time.sleep(.02)
                result=self.send('progress',search=result['search'])
        self.assertEqual(result['state'],'complete')
        self.assertEqual(result['done'],3)
        self.assertEqual([h['state'] for h in result['hits']],['mPossible']*3)
        self.assertEqual(self.http.requests,[('/v1/models',None)]*3)
        self.assertFalse(self.registry.path.exists())

    def test_cancel(self):
        pause=threading.Event()
        with patch.object(mr,'identify',side_effect=lambda *a:pause.wait(1) and None):
            start=self.send('discover',network='192.168.11.0/24',scheme='both',typical=True)
            self.assertEqual(start['state'],'running')
            self.assertEqual(self.registry.run(dict(action='cancel',search=start['search']),2)['problem'],'mStale')
            result=self.send('cancel',search=start['search'])
            pause.set()
            self.assertEqual(result['state'],'cancelled')
            self.assertEqual(result['done'],0)

    def test_protocols(self):
        from unittest.mock import MagicMock
        def response(status,data):
            conn=MagicMock()
            r=conn.getresponse.return_value.__enter__.return_value
            r.status=status
            r.read.return_value=json.dumps(data).encode()
            return conn
        query=('192.168.11.2',8080,'both',lambda:False)
        with patch.object(mr.LocalTarget,'connect',return_value=response(200,{'data':[{'id':'one','object':'model','owned_by':'llamacpp'}]})):
            self.assertEqual(mr.identify(*query)['state'],'mCatalog')
        with patch.object(mr.LocalTarget,'connect',side_effect=[response(404,{}),response(200,{'models':[{'name':'one','digest':'fake','details':{}}]})]):
            self.assertEqual(mr.identify(*query)['provider'],'mOllamaType')
        with patch.object(mr.LocalTarget,'connect',return_value=response(200,{'data':[{'id':'invoice'}]})):
            self.assertEqual(mr.identify(*query)['group'],'other')
        with patch.object(mr.LocalTarget,'connect',return_value=response(404,{})):
            self.assertEqual(mr.identify(*query)['group'],'other')
        with patch.object(mr.LocalTarget,'connect',side_effect=[
                response(200,{'data':[{'id':'one','object':'model'}]}),response(404,{}),
                response(200,{'models':[{'type':'llm','key':'one','display_name':'Example','loaded_instances':[{'id':'one'}]}]})]):
            item=mr.identify(*query)
            self.assertEqual((item['provider'],item['models']),('mLMStudio',{'one':'loaded'}))
        bad=response(200,{})
        bad.request.side_effect=ssl.SSLCertVerificationError()
        with patch.object(mr.LocalTarget,'connect',return_value=bad) as connect:
            self.assertEqual(mr.identify(*query)['state'],'mUntrusted')
            self.assertEqual(connect.call_count,1)

    def test_exclude_listener(self):
        self.registry.own=('192.168.11.3',8443)
        with patch.object(mr,'identify') as check:
            r=self.send('discover',network='192.168.11.3',scheme='both',ports='8443')
            self.assertEqual((r['state'],r['total'],r['hits']),('complete',0,[]))
            check.assert_not_called()
        search=mr.Search(dict(network='192.168.11.3',scheme='both',ports='8443,8080'),1,self.registry.own)
        self.assertEqual(list(search.tasks),[('192.168.11.3',8080)])

    def test_silent_tls(self):
        from unittest.mock import MagicMock
        tls=MagicMock()
        tls.sock=MagicMock()
        tls.sock.fileno.return_value=-1
        tls.request.side_effect=TimeoutError()
        plain=MagicMock()
        plain.getresponse.return_value.__enter__.return_value.status=401
        with patch.object(mr.LocalTarget,'connect',side_effect=[tls,plain,tls]) as connect:
            args=('192.168.11.2',8080)
            r=mr.identify(*args,'both',lambda:False)
            self.assertEqual(r['address'],'http://192.168.11.2:8080')
            self.assertEqual(r['state'],'mPossible')
            self.assertNotIn('Authorization',plain.request.call_args.kwargs['headers'])
            self.assertIsNone(mr.identify(*args,'https',lambda:False))
            self.assertEqual(connect.call_count,3)
