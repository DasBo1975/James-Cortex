import unittest
from james import devices as d


class NameVariants(unittest.TestCase):
    def setUp(self):
        self.p=dict(id='one',device='one',room='Studio',name='Schneeleuchte',
                    aliases=['Seelicht'],function='Zustand',writable=True,
                    write=True,read=True,role='switch',type='boolean')

    def test_complete_names(self):
        p=self.p
        for s in ('Schnee-Leuchte','SCHNEE LEUCHTE','Schne Leuchte','Se Licht'):
            q=f'Ist die {s} eingeschaltet?'
            self.assertEqual(d.locate(q,[p]),(p,None))
            self.assertEqual(d.voice_plan(q,dict(points=[p],rooms=['Studio']),
                             dict(room='Studio',name='Test'),{}),(p,None))
            self.assertEqual(d.locate(f'Schalte {s} aus',[p]),(p,False))
        dim=dict(p,role='level.dimmer',dim=True,dimmer=True)
        self.assertEqual(d.locate('Se Licht 50 Prozent',[dim]),(dim,50))
        self.assertIsNone(d.locate('Schalte nicht Se Licht aus',[p]))
        self.assertFalse(d.target_match('Licht 1 2',dict(p,name='Licht 12')))
        self.assertFalse(d.target_match('Schneileuchte',p))

    def test_conflict(self):
        p=self.p
        other=dict(p,id='two',device='two',name='Se Licht',aliases=[])
        for q in ('Schalte Se Licht an','Ist Se Licht an?','Se Licht 35 Prozent'):
            self.assertIsInstance(d.locate(q,[p,other],clarify=True),str)
        self.assertIsInstance(d.locate('Schalte Se Licht an',[dict(p,write=False)]),str)
