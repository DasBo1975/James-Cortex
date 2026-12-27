import tempfile,unittest,sqlite3
from pathlib import Path
from unittest.mock import patch
from james.databases import Profiles,local
from james.store import Store
from james.settings import Settings


class ProfilesTest(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.db=Profiles(self.root,None)
        self.req=dict(action='probe',name='Lab',host='localhost',port=5432,database='sample',user='reporter',password='not-a-real-password')

    def test_local_and_active_protection(self):
        path=self.root/'local.sqlite'
        self.assertFalse(local(path)['ok'])
        self.assertFalse(path.exists())
        Settings(Store(path),dict(timezone='UTC',models=[]))
        before=path.read_bytes()
        self.assertTrue(self.db.manage(dict(action='check',id='active'),1)['ok'])
        self.assertEqual(path.read_bytes(),before)
        for action in ['activate','remove','save','probe']:
            with self.assertRaises(PermissionError):
                self.db.manage(dict(action=action,id='active'),1)

    @patch('james.databases.diagnose',return_value={'ok':True})
    def test_isolation(self,probe):
        for i in [1,2]:
            t=self.db.manage(dict(self.req,database='sample'+str(i)),1)['ticket']
            cmd=dict(action='save',ticket=t)
            with self.assertRaises(KeyError):
                self.db.manage(cmd,2)
            v=self.db.manage(cmd,1)
            self.assertNotIn(self.req['password'],str(v))
        db=Profiles(self.root,None)
        a,b=db.view()['profiles']
        self.assertNotEqual(a['id'],b['id'])
        with self.assertRaises(ValueError):
            db.manage(dict(a,action='probe',host='other.example'),1)
        with self.assertRaises(PermissionError):
            db.manage(dict(a,action='remove',revision='stale'),1)
        self.assertEqual(db.manage(dict(a,action='remove'),1)['profiles'],[b])
        self.assertIsNone(db.active)

    @patch('james.databases.diagnose',return_value={'ok':False,'problem':'dbWrite'})
    def test_failed_probe(self,probe):
        self.assertNotIn('ticket',self.db.manage(self.req,1))
        self.assertFalse(self.db.view()['profiles'])
