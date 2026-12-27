import json, tempfile, time, unittest, uuid
from pathlib import Path
from unittest.mock import patch
from james import sources, accounts, context
from james.inference import Job
from james.selection import actor
from james.core import Core
from james.store import Store
from james.hub import Denied

def schema(properties):
    return dict(type='object',properties=properties,additionalProperties=False)

CAT={'demo-house_references':schema(dict(body=schema(dict(query=dict(type='string'))))),
     'demo-get_states':schema(dict(ids=dict(type='array',items=dict(type='string')))),
     'notes-knowledge_search':schema(dict(query=dict(type='string'))),
     'sys-pve_list_nodes':schema({}),'lib-search_james':schema({}),
     'docs-read_document':schema({}),'x-set_state':schema({})}


class TestSources(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base=Path(tmp.name)
        db=patch.object(accounts,'DB',base/'accounts.sqlite')
        db.start()
        self.addCleanup(db.stop)
        accounts.initialize()
        with accounts.db() as c:
            for i,(admin,rights) in enumerate([(1,'control'),(0,'none'),(0,'read')]):
                c.execute("INSERT INTO users(name,admin,devices,status) VALUES(?,?,?,'active')",(str(i),admin,rights))
        self.manager=sources.Sources(base/'sources.json')
        self.core=Core(Store(base/'local.sqlite'),dict(models=[],timezone='UTC'),'')
        self.core.sources=self.manager
        self.calls=[]
        self.names=list(CAT)
        def rpc(reader,method,params=None):
            if method=='tools/list':
                return dict(tools=[dict(name=n,inputSchema=CAT[n],annotations={'readOnlyHint':n!='x-set_state'}) for n in self.names])
            if method!='tools/call':
                return {}
            n=params['name']
            self.calls.append(n)
            if n=='demo-house_references':
                data=dict(revision=1,total=1,items=[dict(id='sensor.demo',name='Atelier',
                    rooms=['Atelier'],role='value.temperature',unit='°C',property='temperature',n=5)])
            elif n=='demo-get_states':
                data=dict(states=[dict(id='sensor.demo',value=21,ack=True,q=0,ts=int(time.time()*1000)-5000)])
            else:
                data={'result':'sample'}
            return dict(content=[dict(type='text',text=json.dumps(data))])
        m=patch.object(sources.Reader,'rpc',rpc)
        m.start()
        self.addCleanup(m.stop)
        self.token=actor.set(1)
        self.addCleanup(actor.reset,self.token)

    def enable(self,shared=False):
        result=self.manager.manage(dict(action='probe',url='https://hub.example/mcp',revision='',token='demo-only'),1)
        self.assertNotIn('x-set_state',result['choices'])
        request=dict(action='save',revision='',ticket=result['ticket'],tools=result['choices'],shared=shared)
        with self.assertRaises(Denied):
            self.manager.manage(request,2)
        with self.assertRaises(Denied):
            self.manager.manage(dict(request,tools=['x-set_state']),1)
        view=self.manager.manage(request,1)
        self.assertNotIn('demo-only',json.dumps(view))

    def test_inventory(self):
        self.enable()
        self.core._models={'demo':dict(id='demo',label='Test',endpoint='https://invalid.invalid',
                                       upstream='test',context=65536,max_output=512)}
        bodies=[]
        def sample(url,key,body,job,metric):
            bodies.append(body)
            metric['finish']='stop'
            yield 'OK.'
        events=[]
        with patch('james.core.stream',sample):
            self.core.ask(dict(chat=None,turn=uuid.uuid4().hex,model='demo',
                          question='Erkläre die Temperatur im Atelier.',limit=128),events.append)
        self.assertEqual(self.calls,['demo-house_references','demo-get_states'])
        self.assertEqual(events[-1]['stats']['route'],'B')
        self.assertIn('21 °C',bodies[0]['messages'][-1]['content'])
        self.assertNotIn('tools',bodies[0])

    def test_native_dispatch(self):
        from james.model_registry import endpoint
        self.enable()
        target=endpoint(dict(address='http://127.0.0.1:1234',api='openai'),dict(options=dict(read_tools=True)))
        self.core._models={'demo':dict(id='demo',label='Test',endpoint=target,
                                      upstream='test',context=65536,max_output=512)}
        bodies=[]
        def sample(url,key,body,job,metric):
            bodies.append(json.loads(json.dumps(body)))
            if len(bodies)==1:
                metric.update(finish='tool_calls',_calls={0:dict(id='call1',name='notes-knowledge_search',arguments='{"query":"demo"}')})
            else:
                metric['finish']='stop'
                yield 'OK.'
        events=[]
        with patch('james.core.stream',sample):
            self.core.ask(dict(chat=None,turn=uuid.uuid4().hex,model='demo',question='Find notes about the project.',limit=128),events.append)
        self.assertEqual(self.calls,['notes-knowledge_search'])
        self.assertEqual(bodies[-1]['messages'][-1]['tool_call_id'],'call1')
        self.assertEqual(events[-1]['stats']['rounds'],2)

    def test_roles_and_revocation(self):
        self.enable(True)
        actor.set(2)
        self.assertIsNone(self.manager.open(Job('no'),{}))
        actor.set(3)
        remote=self.manager.open(Job('read'),dict(tool_ms=0))
        self.assertIn('notes-knowledge_search',remote.wires)
        self.assertEqual(remote.call('notes-knowledge_search',{'query':'demo'}),dict(result='sample'))
        with self.assertRaises(Denied):
            remote.call('x-set_state',{})
        self.manager.manage(dict(action='remove',revision=self.manager.view()['revision']),1)
        with self.assertRaises(Denied):
            remote.call('demo-get_states',dict(ids=['sensor.demo']))

    def test_no_downgrade_and_changed_catalog(self):
        with self.assertRaises(ValueError):
            self.manager.manage(dict(action='probe',revision='',url='http://hub.example/mcp'),1)
        self.enable()
        actor.set(3)
        self.assertIsNone(self.manager.open(Job('private'),{}))
        actor.set(1)
        self.names.remove('demo-get_states')
        stats=dict(tool_ms=0)
        self.assertIsNone(self.manager.open(Job('changed'),stats))
        self.assertTrue(stats['partial'])

    def test_managed_grants(self):
        from types import SimpleNamespace
        self.enable()
        remote=self.manager.open(Job('catalog'),dict(tool_ms=0))
        endpoint=SimpleNamespace(managed=True,source_grants={})
        stats={}
        self.assertEqual(sources.combine(None,{},remote,'test',endpoint,stats)[1],{})
        self.assertTrue(stats['restricted_catalog'])
        endpoint.source_grants={remote.cfg['url']:remote.cfg['tools']}
        selected=sources.combine(None,{},remote,'Show notes',endpoint,stats)[1]
        self.assertEqual(list(selected),['notes-knowledge_search'])
        self.assertNotIn('x-set_state',selected)
        self.assertFalse(stats['restricted_catalog'])

    def test_title_scope(self):
        from james.reads import title_view
        data=json.dumps(dict(total=2,data=[dict(id=i,name=str(i),url='/test',extra='meta') for i in [3,7]]))
        for q in ['Nenne die Seitentitel','Show the titles']:
            self.assertEqual([x['id'] for x in json.loads(title_view(q,data))['data']],[3,7])
        for q in ['Titel und Links','Titles and content','Find documents']:
            self.assertEqual(title_view(q,data),data)

    def test_time_adjectives(self):
        from james.context import requests
        for q in ['Wie ist die aktuelle Temperatur im Büro einzuschätzen?', 'Nenne den momentanen Zustand im Büro']:
            self.assertEqual(requests(q)[0]['names'],['buero'])

    def test_multiple_independent_sources(self):
        self.enable()
        first=self.manager.view()
        probe=self.manager.manage(dict(action='probe',id='',revision='',url='https://other.example/mcp'),1)
        self.assertEqual(len(probe['details']),len(CAT))
        second=self.manager.manage(dict(action='save',id='',revision='',ticket=probe['ticket'],
                                         tools=['notes-knowledge_search'],shared=True),1)
        self.manager=sources.Sources(self.manager.path)
        self.assertEqual(len(self.manager.view()['servers']),2)
        session=self.manager.open(Job('multi'),dict(tool_ms=0))
        duplicate=[k for k in session.wires if k.endswith('notes-knowledge_search')]
        self.assertEqual(len(duplicate),2)
        for k in duplicate:
            self.assertEqual(session.call(session.wires[k],dict(query='demo')),dict(result='sample'))
        req=dict(action='test',id=second['id'],revision=second['revision'],tool='notes-knowledge_search',args={'query':'check'})
        self.assertEqual(self.manager.manage(req,1)['result'],dict(result='sample'))
        with self.assertRaises(Denied):
            self.manager.manage(dict(req,tool='x-set_state'),1)
        actor.set(3)
        self.assertEqual(list(self.manager.open(Job('shared'),dict(tool_ms=0)).wires),['notes-knowledge_search'])
        self.manager.manage(dict(req,action='remove'),1)
        self.assertIsNone(self.manager.open(Job('revoked'),dict(tool_ms=0)))
        self.assertEqual(self.manager.view(),first)

    def test_unknown_read_name_and_conflicting_hints(self):
        def rpc(reader,method,params=None):
            if method!='tools/list':
                return {}
            return dict(tools=[dict(name='get_states',inputSchema=schema({})),
                               dict(name='totally.new',inputSchema=schema({}),annotations={'readOnlyHint':True}),
                               dict(name='get_report',inputSchema=schema({}),
                                    annotations={'readOnlyHint':True,'destructiveHint':True})])
        with patch.object(sources.Reader,'rpc',rpc):
            probe=self.manager.manage(dict(action='probe',revision='',url='https://other.example/mcp'),1)
            self.assertEqual(probe['choices'],['totally.new'])
            self.assertFalse(any(t['saved'] for t in probe['details']))
            with self.assertRaises(Denied):
                self.manager.manage(dict(action='save',revision='',ticket=probe['ticket'],tools=['get_states']),1)

    def test_original_config_stays_intact(self):
        self.enable()
        original=self.manager.current
        self.manager.path.write_text(json.dumps(original))
        restored=sources.Sources(self.manager.path)
        self.assertEqual(restored.current,original)
        self.assertEqual(restored.view()['id'],'primary')
        self.assertEqual(json.loads(restored.path.read_text()),original)

    def test_labels_and_refresh_never_grant_new_tools(self):
        self.names=['notes-knowledge_search']
        d=dict(id='',revision='',url='https://other.example/mcp',kind='hub')
        result=self.manager.manage(dict(d,action='probe'),1)
        labels={'notes-knowledge_search':dict(title='Lookup',group='Library')}
        view=self.manager.manage(dict(d,action='save',ticket=result['ticket'],tools=self.names,labels=labels),1)
        self.names=['notes-knowledge_search','docs-read_document']
        d.update(id=view['id'],revision=view['revision'])
        probe=self.manager.manage(dict(d,action='probe'),1)
        self.assertEqual([x['name'] for x in probe['details'] if x['saved']],['notes-knowledge_search'])
        self.assertEqual(self.manager.view()['labels'],labels)
        self.assertEqual(self.manager.view()['kind'],'hub')
        self.manager.manage(dict(d,action='save',ticket=probe['ticket'],tools=[],labels=labels),1)
        self.assertIsNone(self.manager.open(Job('disabled'),dict(tool_ms=0)))
