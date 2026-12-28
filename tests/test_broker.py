"""Exercise the actual standalone configuration against a synthetic read-only transport."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from james import standalone as app
from james.direct import Simple, AuthenticationFailed

POINT='demo.0.light'
CAT='enum.example.lights'


def response(api,path,auth=True):
    if not auth or api.auth!=Simple('example.test',8087,'member','example-only',None).auth:
        raise AuthenticationFailed()
    if path.startswith('/set/'):
        raise AssertionError('No device writes')
    if path.startswith('/get/'):
        return dict(_id=POINT,type='state',ack=True,val=True,ts=1)
    return {CAT:dict(_id=CAT,type='enum',common=dict(members=[POINT])),
            'enum.empty':dict(_id='enum.empty',type='enum',common=dict(members=[])),
            POINT:dict(_id=POINT,type='state',common=dict(role='switch.light',type='boolean',read=True,write=True))}


class BrokerTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base=Path(tmp.name)
        for obj,key,value in [(app,'ROOT',base),(app,'BROKER',base/'io.json'),(Simple,'_request',response)]:
            p=patch.object(obj,key,value)
            p.start()
            self.addCleanup(p.stop)
        self.server=SimpleNamespace()
        self.restart()

    def restart(self):
        app.open_core(self.server,dict(name='Demo',zone='UTC',language='de'))
        self.send=self.server.broker.run

    def discover(self,**kw):
        cfg=dict(action='discover',address='https://example.test:8087',user='member',password='example-only')
        return self.send(dict(cfg,**kw))

    def test_require_exact_category(self):
        self.assertEqual(self.discover(password='wrong')['error'],'auth')
        r=self.discover(expected='enum.missing')
        self.assertIn(CAT,r['categories'])
        for category,error in [('', 'missing'),('enum.missing','missing'),('enum.empty','empty')]:
            for op in ('preview','save'):
                self.assertEqual(self.send(dict(action=op,ticket=r['ticket'],category=category,mapping={}))['error'],error)
        self.assertFalse(app.BROKER.exists())
        self.assertIsNone(self.server.core.direct)

    def test_lifecycle(self):
        d=dict(ticket=self.discover()['ticket'],category=CAT)
        self.assertIn('error',self.send(dict(d,action='save',mapping={})))
        result=self.send(dict(d,action='preview'))
        self.assertFalse(result['points'][0]['assigned'])
        r=self.send(dict(d,action='save'))
        self.assertEqual(r['settings']['items'][-1]['state'],'ready')
        self.assertNotIn('password',r['config'])
        self.restart()
        sel=self.server.core.direct
        def edit(action,**values):
            return sel.manage(dict(action=action,revision=sel.current()[0],edit=values))
        first=sel.view()['points'][0]
        self.assertFalse(first['read'] or first['write'])
        edit('room',**{'from':'','to':'Demo'})
        prop=dict(key=first['key'],function='Power',read=True,write=True,dim=False)
        device=dict(device=None,name='Demo',aliases=['Example'],article='',room='Demo',members=[prop])
        saved=edit('device',**device)['points'][0]
        self.assertTrue(saved['write'])
        self.assertEqual(sel.manage(dict(action='measure',revision=sel.current()[0],key=first['key']))['text'][:4],'True')
        edit('room',**{'from':'Demo','to':'New'})
        kept=edit('room',**{'from':'New','to':'','detach':True})['points'][0]
        self.assertEqual((kept['room'],kept['device']),('',saved['device']))
        from james.selection import actor
        token=actor.set(2)
        try:
            with patch('james.accounts.access',return_value='read'):
                self.assertFalse(sel(None).selection()[0]['write'])
                self.assertFalse(sel.reserve('x',sel.current()[0],first['key']))
            with patch('james.accounts.access',return_value='none'):
                self.assertFalse(sel(None).selection())
        finally:
            actor.reset(token)
        self.assertEqual(self.discover(address='https://other.test:8087',password='')['error'],'account')
        d['ticket']=self.discover(password='')['ticket']
        self.assertTrue(self.send(dict(d,action='preview'))['points'][0]['assigned'])
        self.send(dict(d,action='save'))
        self.restart()
        sel=self.server.core.direct
        self.assertTrue(sel.view()['points'][0]['write'])
        current=sel.current()
        with patch.object(Simple,'snapshot',side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                edit('sync')
        self.assertEqual(sel.current(),current)
        with patch.object(Simple,'snapshot',return_value={}):
            self.assertFalse(edit('sync')['points'])
        self.assertFalse(edit('sync')['points'][0]['write'])
        self.send(dict(action='remove',config=r['config']))
        self.restart()
        self.assertFalse(app.BROKER.exists())
        self.assertIsNone(self.server.core.direct)

    def test_direct_without_inference(self):
        d=dict(ticket=self.discover()['ticket'],category=CAT)
        self.send(dict(d,action='preview'))
        self.send(dict(d,action='save'))
        core=self.server.core
        sel=core.direct
        rev,rows=sel.current()
        prop=dict(key=next(iter(rows)),function='Zustand',read=True,write=False,dim=False)
        device=dict(device=None,name='Testlampe',aliases=[],article='die',room='',members=[prop])
        sel.manage(dict(action='device',revision=rev,edit=device))
        core.registry=None
        core._models={'offline':dict(id='offline',label='Test',endpoint='https://invalid.invalid',
                                     upstream='test',context=8192,max_output=512)}
        with patch('james.core.stream',side_effect=AssertionError('unexpected inference')),patch('james.core.prompt_tokens',side_effect=AssertionError('unexpected tokenizer')):
            events=[]
            core.ask(dict(chat=None,turn='a'*32,model='offline',question='Ist die Testlampe an?',limit=128),events.append)
            self.assertEqual(events[-1]['stats']['route'],'A')
            self.assertEqual(events[-1]['stats']['rounds'],0)
            self.assertEqual(events[-1]['state'],'done')

    def test_inventory_context(self):
        import time
        d=dict(ticket=self.discover()['ticket'],category=CAT,context_enabled=True)
        self.send(dict(d,action='preview'))
        self.send(dict(d,action='save'))
        self.restart()
        core=self.server.core
        sel=core.direct
        rev,rows=sel.current()
        prop=dict(key=next(iter(rows)),function='Zustand',read=True,write=False,dim=False)
        device=dict(device=None,name='Testlampe',aliases=[],article='die',room='',members=[prop])
        sel.manage(dict(action='device',revision=rev,edit=device))
        core.registry=None
        core._models={'offline':dict(id='offline',label='Test',endpoint='https://invalid.invalid',
                                     upstream='test',context=65536,max_output=512)}
        core.memory.manage(dict(action='add',confirmed=True,kind='personal',text='Testlampe Archivnotiz'))
        core.memory.manage(dict(action='add',confirmed=True,kind='personal',text='Testlampe Geheimnotiz',privacy='private'))
        bodies=[]
        def sample(url,key,body,job,metric):
            bodies.append(body)
            metric['finish']='stop'
            yield 'OK.'
        def run(q,t):
            events=[]
            core.ask(dict(chat=None,turn=t*32,model='offline',question=q,limit=128),events.append,account=True)
            return events[-1]['stats']
        with patch('james.core.stream',sample),patch.object(Simple,'state',return_value=dict(
                id=POINT,value=True,ts=int(time.time()*1000)-5000,ack=True,q=0)) as read:
            self.assertEqual(run('Erkläre mir den Schaltzustand der Testlampe.','b')['route'],'B')
            self.assertEqual(read.call_count,1)
            self.assertNotIn('tools',bodies[0])
            self.assertIn(POINT,bodies[0]['messages'][-1]['content'])
            self.assertIn('Archivnotiz',str(bodies[0]))
            self.assertNotIn('Geheimnotiz',str(bodies[0]))
            with patch.object(core.memory,'notes',side_effect=AssertionError('unexpected memory')):
                self.assertEqual(run('Ist die Testlampe an?','a')['rounds'],0)
            self.assertEqual(len(bodies),1)
            self.assertEqual(run('Explain the light of Testlampe.','d')['route'],'B')
            self.assertEqual(read.call_count,3)  # B, A, B
            from james import context
            parts=context.requests('Erkläre mir Schaltzustand und Helligkeit der Leuchte im Atelier.')
            self.assertEqual(len(parts),1)
            self.assertEqual(parts[0]['props'],{'switch','brightness'})
            overview=run('Welche Geräte gibt es?','e')
            self.assertEqual(overview['route'],'C')
            self.assertEqual(overview['memory_count'],0)
            self.assertEqual(run('Erzähle eine Geschichte zum Wort Archivnotiz.','f')['route'],'C')
            self.assertIn('Archivnotiz',str(bodies[-1]))
            self.assertNotIn('Geheimnotiz',str(bodies[-1]))
            self.assertIn('Testlampe',overview['orientation'])
            self.assertNotIn(POINT,overview['orientation'])
            self.assertEqual(read.call_count,3)
            core.direct.api.context_enabled=False
            self.assertEqual(run('Erkläre mir den Schaltzustand der Testlampe.','c')['route'],'C')
            self.assertNotIn(POINT,bodies[-1]['messages'][-1]['content'])

    def test_native_read_rounds(self):
        from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
        from james.model_registry import endpoint
        import threading,time,json
        d=dict(ticket=self.discover()['ticket'],category=CAT,context_enabled=True)
        self.send(dict(d,action='preview'))
        self.send(dict(d,action='save'))
        core=self.server.core
        rev,rows=core.direct.current()
        prop=dict(key=next(iter(rows)),function='Zustand',read=True,write=False,dim=False)
        device=dict(device=None,name='Testlampe',aliases=[],article='die',room='',members=[prop])
        core.direct.manage(dict(action='device',revision=rev,edit=device))
        bodies=[]
        class Provider(BaseHTTPRequestHandler):
            def log_message(self,*a):
                pass
            def do_POST(self):
                bodies.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
                self.send_response(200)
                self.send_header('Content-Type','text/event-stream')
                self.end_headers()
                n=len(bodies)
                if n<=2:
                    name,args=('list_devices',{}) if n==1 else ('get_states',dict(ids=[POINT]))
                    call=dict(index=0,id='read'+str(n),type='function',function=dict(name=name,arguments=json.dumps(args)))
                    choice=dict(delta=dict(tool_calls=[call]),finish_reason='tool_calls')
                else:
                    choice=dict(delta=dict(content='OK.'),finish_reason='stop')
                self.wfile.write(('data: '+json.dumps(dict(choices=[choice]))+'\n\ndata: [DONE]\n\n').encode())
        http=ThreadingHTTPServer(('127.0.0.1',0),Provider)
        threading.Thread(target=http.serve_forever,daemon=True).start()
        self.addCleanup(http.server_close)
        self.addCleanup(http.shutdown)
        target=endpoint(dict(address='http://127.0.0.1:'+str(http.server_port),api='openai'),
                        dict(options=dict(read_tools=True)))
        core.registry=None
        core._models={'offline':dict(id='offline',label='Test',endpoint=target,
                                     upstream='test',context=65536,max_output=512)}
        def ask(t):
            events=[]
            core.ask(dict(chat=None,turn=t*32,model='offline',question='Was kann ich bei mir alles abfragen?',limit=128),events.append)
            return events[-1]['stats']
        with patch.object(Simple,'state',return_value=dict(
                id=POINT,value=True,ts=int(time.time()*1000)-5000,ack=True,q=0)) as read:
            stats=ask('a')
            self.assertEqual(stats['route'],'C')
            self.assertEqual(stats['rounds'],3)
            self.assertEqual(read.call_count,1)
            self.assertEqual({f['function']['name'] for f in bodies[0]['tools']},
                             {'list_devices','get_states','list_rooms'})
            self.assertNotIn('read_tools',bodies[0])
            self.assertNotIn(POINT,json.dumps(bodies[0]))
            self.assertIn(POINT,bodies[1]['messages'][-1]['content'])
            self.assertTrue(json.loads(bodies[2]['messages'][-1]['content'])['states'][0]['value'])
            core.direct.api.context_enabled=False
            ask('b')
            self.assertNotIn('tools',bodies[-1])

    def test_anonymous(self):
        self.assertEqual(self.discover(authenticate=False)['error'],'defaultNotice')
        address='http://example.test:8087'
        self.assertEqual(self.discover(address=address,authenticate=False)['error'],'httpWarn')
        self.assertEqual(self.discover(authenticate=False,allow_admin=True)['error'],'needsAuth')
        with patch.object(Simple,'_request',return_value={CAT:dict(type='enum')}):
            self.assertIn(CAT,self.discover(address=address,acceptHttp=True,authenticate=False,allow_admin=True)['categories'])
            self.assertFalse(self.server.broker.pending['cfg']['password'])
            self.assertFalse(self.server.broker.pending['cfg']['user'])


class Transport(unittest.TestCase):
    def test_no_downgrade(self):
        with patch('http.client.HTTPConnection') as plain,patch('http.client.HTTPSConnection') as tls:
            tls.return_value.getresponse.side_effect=OSError()
            with self.assertRaises(OSError):
                Simple('example.test',8087,'','',None,authenticate=False).categories()
            plain.assert_not_called()
            self.assertNotIn('Authorization',tls.return_value.request.call_args.kwargs['headers'])
