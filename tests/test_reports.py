import time, tempfile, uuid, unittest
from pathlib import Path
from unittest.mock import patch, Mock
from james.core import Core
from james.store import Store
from james.direct import Simple, reading, input_valid, Denied
from james.selection import Selection

class Reports(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        s=Store(Path(tmp.name)/'test.sqlite')
        self.c=Core(s,dict(models=[],timezone='UTC'),'')
        self.c.settings.save(dict(name='Orion',language='de',zone='UTC'))
        api=Simple('example.test',8087,'','','enum.sample',authenticate=False)
        self.id='alias.0.example'
        spec=dict(type='boolean',role='switch',unit='',read=True,write=True)
        objects={api.category:dict(type='enum',common=dict(members=[self.id])),
                 self.id:dict(type='state',common=dict(spec,alias=dict(id='sample.0.input'))),
                 'sample.0.input':dict(type='state',common=spec)}
        api.object=objects.__getitem__
        api.categories=lambda:[api.category]
        self.raw={'from':'system.adapter.sample.0','val':True,'ts':int(time.time()*1000)-5000,'ack':False,'q':0}
        api.state=lambda name:reading(name,self.raw)
        self.write=api.write=Mock(side_effect=AssertionError)
        self.sel=self.c.direct=Selection(s,api)
        self.sel.sync()
        self.sel.manage(dict(action='room',revision=1,edit={'from':'','to':'Studio'}))
        key=self.sel.view()['points'][0]['key']
        self.member=dict(key=key,read=True,write=False,dim=False,binding=key,function='Zuhause')
        self.rule=dict(source=self.raw['from'],maxAge=60)
        s.save_satellite('demo','Demo','Studio',True)

    def save(self,**changes):
        p=self.sel.view()['points'][0]
        edit=dict(device=p.get('device'),name='Robin',room='Studio',article='',aliases=[],members=[dict(self.member,**changes)])
        self.sel.manage(dict(action='device',revision=self.sel.current()[0],edit=edit))

    def ask(self):
        events=[]
        with patch('james.core.stream',side_effect=AssertionError),patch('james.learning.policy',side_effect=AssertionError):
            self.c.ask(dict(turn=uuid.uuid4().hex,chat=None,question='Ist Robin zu Hause?',model=''),events.append,
                       satellite=self.c.store.satellite('demo'))
        stats=events[-1]['stats']
        self.assertEqual((stats['route'],stats['rounds']),('A',0))
        self.write.assert_not_called()
        return ''.join(e.get('delta','') for e in events)

    def test_explicit_report(self):
        self.save()
        self.assertIn('fehlt',self.ask())
        self.save(report=self.rule)
        self.sel.sync()
        self.assertIn('zu Hause',self.ask())
        self.raw['val']=False
        self.assertIn('nicht zu Hause',self.ask())
        self.assertIs(self.raw['ack'],False)
        self.save(report=None)
        self.assertIn('fehlt',self.ask())

    def test_reject(self):
        self.save(report=self.rule)
        for override in [{'from':'system.adapter.other.0','ack':True},{'from':None},{'ts':self.raw['ts']+100000},
                         {'ts':self.raw['ts']-61000},{'q':32},{'val':1},{'ack':0}]:
            with self.subTest(override=override),patch.dict(self.raw,override):
                self.assertIn('fehlt',self.ask())

    def test_control(self):
        for opt in [dict(write=True),dict(dim=True),dict(read=False),dict(report={}),dict(report=dict(source='*',maxAge=None)),
                    dict(report=dict(source=self.raw['from'],maxAge=-1))]:
            with self.assertRaises(Denied):
                self.save(**dict({'report':self.rule},**opt))
        self.save(report=self.rule)
        info=self.sel.manage(dict(action='measure',key=self.member['key'],revision=self.sel.current()[0]))
        self.assertEqual(info['source'],self.raw['from'])
        self.assertIs(info['ack'],False)
        self.assertEqual(info['quality'],0)
