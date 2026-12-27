"""Synthetic migration contracts only, no live device or private data."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from james import devices, direct, selection, pg
from james.store import Store


class Compatibility(unittest.TestCase):
    def test_virtual_voice_and_text(self):
        import time,uuid
        from james.core import Core
        with tempfile.TemporaryDirectory() as tmp:
            s=Store(Path(tmp)/'demo.sqlite')
            c=Core(s,dict(models=[],timezone='UTC'),'')
            c.settings.save(dict(name='Orion',language='de',zone='UTC'))
            self.assertIn('Orion',c.profile.prompt({},'Orion')[0])
            api=direct.Simple('example.test',8087,'','','enum.sample',authenticate=False)
            spec=dict(type='number',role='level.dimmer',unit='',min=0,max=100,read=True,write=True)
            switch=dict(type='boolean',role='switch',read=True,write=True)
            ids=['demo.0.light','demo.0.person']
            objects={api.category:dict(type='enum',common=dict(members=ids))}
            for name,shape in zip(ids,[spec,switch]):
                objects[name]=dict(type='state',common=dict(shape,alias=dict(id=name+'.raw')))
                objects[name+'.raw']=dict(type='state',common=shape)
            api.object=objects.__getitem__
            api.categories=lambda:[api.category]
            api.clock.source_ms=time.time_ns()//1000000-5000
            values={ids[0]+'.raw':(70,api.clock.source_ms),ids[1]:(True,api.clock.source_ms)}
            def read(name):
                val,ts=values[name]
                return dict(id=name,value=val,ts=ts,ack=True,q=0)
            def write(name,value):
                values[name]=(value,time.time_ns()//1000000)
            api.state=read
            api.write=Mock(side_effect=write)
            sel=c.direct=selection.Selection(s,api)
            sel.sync()
            sel.manage(dict(action='room',revision=1,edit={'from':'','to':'Studio'}))
            for p in sel.view()['points']:
                dim=p['role']=='level.dimmer'
                member=dict(key=p['key'],read=True,write=False,dim=dim,binding=p['key'],
                            function='Helligkeit' if dim else 'Zuhause')
                edit=dict(device=None,name='Leuchte' if dim else 'Robin',room='Studio',article='',
                          aliases=[],members=[member])
                sel.manage(dict(action='device',revision=sel.current()[0],edit=edit))
            s.save_satellite('demo','Demo','Studio',True)
            with patch('james.core.stream',side_effect=AssertionError),patch('james.learning.policy',side_effect=AssertionError):
                for q,voice in [('Orion, ist Robin zu Hause?',False),('Ist Robin zuhause?',True),('40 Prozent',True)]:
                    events=[]
                    c.ask(dict(turn=uuid.uuid4().hex,chat=None,question=q,model=''),events.append,
                          satellite=s.satellite('demo') if voice else None)
                    stats=events[-1]['stats']
                    self.assertEqual((stats['route'],stats['rounds']),('A',0))
                    if 'Robin' in q:
                        self.assertIn('zu Hause',''.join(e.get('delta','') for e in events))
            api.write.assert_called_once_with(ids[0]+'.raw',40)
            self.assertEqual(s.voice_diagnostics()[0]['switchProof'],'verified')

    def test_move_satellite(self):
        from james.voices import Voices
        with tempfile.TemporaryDirectory() as tmp:
            sel=selection.Selection(Store(Path(tmp)/'demo.sqlite'),None)
            path=Path(tmp)/'voices.json'
            v=Voices(path,lambda:sel.view()['rooms'])
            v.cfg['items']['s']=dict(role='satellite',room='Studio')
            def edit(before,after):
                return v.room_edit(sel,dict(action='room',revision=sel.current()[0],
                    edit={'from':before,'to':after,'detach':not after}))
            edit('','Studio')
            with patch.object(Path,'replace',side_effect=OSError):
                self.assertRaises(OSError,edit,'Studio','Hall')
            self.assertEqual(sel.view()['rooms'],['Studio'])
            edit('Studio','Hall')
            self.assertEqual(Voices(path,None).cfg['items']['s']['room'],'Hall')
            edit('Hall','')
            self.assertEqual(Voices(path,None).cfg['items']['s']['room'],'')

    def test_presence(self):
        points=[dict(id=str(n),device=str(n),name=name,aliases=[],room='Group',type='boolean',
                     role='switch',function='Zuhause',read=True,writable=True,write=False)
                for n,name in enumerate(('Robin','Alex','Kim'))]
        for p in points:
            for prop in ('noch zu Hause','anwesend','zuhause'):
                text='Ist '+p['name']+' '+prop+'?'
                self.assertEqual(devices.locate(text,points),(p,None))
                self.assertEqual(devices.voice_plan(text,dict(points=points,rooms=['Group']),
                                 dict(room='Studio',name='Test'),{}),(p,None))
            self.assertIn('nicht zu Hause',devices.describe(p,dict(wert=False)))
            self.assertIsInstance(devices.locate('Schalte '+p['name']+' an',points),str)
        self.assertIsNone(devices.locate('Ist Kim zuhause?', [dict(points[-1],read=False)]))

    def test_dimmer(self):
        p=dict(id='demo.0.level',key='bind',role='level.dimmer',type='number',
               min=0,max=100,unit='',target='sample.0.value',writable=True)
        for changes in (dict(unit='W'),dict(role='value'),dict(max=255),dict(min=1),dict(writable=False)):
            self.assertFalse(selection.capabilities(dict(p,**changes))[1])
        api=Mock()
        api.snapshot.return_value={p['id']:p}
        api.clock.source_ms=10
        job=SimpleNamespace(id='a',cancelled=SimpleNamespace(is_set=lambda:False))
        for dim in [False,True]:
            grants={'bind':dict(name='Demo',function='Level',aliases=[],room='',read=True,dim=dim,device='one')}
            h=direct.Direct(api,job,grants,2,lambda *args:True)
            self.assertEqual(h.dispatch('catalog')['points'][0]['dim'],dim)
            def send(v):
                h.dispatch('switch',mode='dim',key='bind',value=v,revision=2)
            for value in (0,101,True):
                self.assertRaises(direct.Denied,send,value)
            if not dim:
                self.assertRaises(direct.Denied,send,40)
            else:
                send(40)
        api.write.assert_called_once_with(p['target'],40)

    def test_diagnostics_do_not_interrupt(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'voice.sqlite'
            store=Store(path)
            stats=dict(voice=dict(source='test',engine='Demo',speaker='Sample',tts=21,stt=19))
            with store.db() as db:
                db.execute("INSERT INTO chats VALUES('a','Sample','',0)")
                db.execute("INSERT INTO turns(id,chat,model,question,stats) VALUES('t','a','','Test',?)",(json.dumps(stats),))
            item,=Store.read_diagnostics(path)
            self.assertEqual(item['state'],'running')
            self.assertEqual(item['times']['tts'],21)
            self.assertEqual(item['speech']['voice'],'Sample')
            self.assertIsNone(item['times']['ready'])

    def test_pg_diagnostics_translation(self):
        con=Mock()
        con.execute.return_value=[]
        Store.diagnostics_rows(pg.Session(con))
        sql=con.execute.call_args.args[0]
        self.assertNotIn('json_extract',sql)
        self.assertNotIn('json_type(',sql)
        self.assertIn('jsonb_typeof',sql)
        self.assertIn('::bigint',sql)
