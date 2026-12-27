"""Only temporary databases, no network or production paths."""
import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from james import accounts as a


class Onboarding(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        ctx=patch.object(a,'DB',Path(tmp.name)/'accounts.sqlite')
        ctx.start()
        self.addCleanup(ctx.stop)
        a.attempts.clear()
        a.initialize()

    def claim(self,i=0):
        return a.authenticate('claim',dict(name='trial'+str(i),password='a'),str(i))

    def test_admin_changes(self):
        self.claim()
        edit=dict(action='edit',id=1,name='trial0',role='member',devices='none')
        for change in (edit,dict(action='blocked',id=1),dict(action='delete',id=1,confirm='trial0')):
            with self.assertRaisesRegex(a.AccountError,'lastAdmin'):
                a.manage(change,1)
        a.manage(dict(action='create',role='member',devices='none',name='demo',password='x'),1)
        with self.assertRaisesRegex(a.AccountError,'denied'):
            a.manage(dict(action='active',id=1),2)
        a.manage(dict(edit,id=2,name='member',devices='read'),1)
        self.assertEqual(a.access(2),'read')
        a.manage(dict(action='reset',id=2,password='y'),1)
        key=a.authenticate('login',dict(name='member',password='y'),'local')['key']
        a.manage(dict(action='blocked',id=2),1)
        self.assertNotIn(a.digest(key),a.sessions)
        a.manage(dict(action='active',id=2),1)
        with self.assertRaisesRegex(a.AccountError,'confirmName'):
            a.manage(dict(action='delete',id=2),1)
        a.manage(dict(action='delete',id=2,confirm='member'),1)
        self.assertEqual(a.access(2),'none')

    def test_race_and_deletion(self):
        start=threading.Barrier(6)
        def run(i):
            start.wait()
            return self.claim(i)
        with ThreadPoolExecutor(6) as pool:
            result=list(pool.map(run,range(6)))
        self.assertEqual(result.count({}),1)
        self.assertEqual(result.count('invalid'),5)
        with a.db() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM users WHERE admin=1').fetchone()[0],1)
            self.assertFalse(c.execute('SELECT 1 FROM bootstrap').fetchone())
            c.execute('DELETE FROM users')
        self.assert_locked()

    def assert_locked(self):
        with self.assertRaises(sqlite3.Error):
            a.public_state()
        with self.assertRaises(sqlite3.Error):
            self.claim()

    def test_missing_corrupt_empty(self):
        a.DB.unlink()
        self.assert_locked()
        self.assertFalse(a.DB.exists())
        a.DB.write_bytes(b'broken database')
        self.assert_locked()
        a.DB.write_bytes(b'')
        self.assert_locked()

    def test_partial(self):
        with a.db() as c:
            c.execute('DELETE FROM policy')
        self.assert_locked()

    def test_language_upgrade(self):
        self.assertEqual(self.claim(),{})
        with a.db() as c:
            c.execute('ALTER TABLE users DROP COLUMN ui_language')
        a.upgrade()
        a.set_language(1,'en')
        a.upgrade()
        with a.db() as c:
            self.assertEqual(tuple(c.execute('SELECT ui_language,admin FROM users').fetchone()),('en',1))
        self.assertFalse(a.public_state()['first'])

    def test_upgrade(self):
        self.assertEqual(self.claim(),{})
        with a.db() as c:
            c.execute('DROP TABLE bootstrap')
        self.assertFalse(a.public_state()['first'])
        self.assertEqual(self.claim(),'invalid')
        self.assertEqual(a.authenticate('register',dict(name='other',password='x'),'x'),'closed')
        self.assertIn('key',a.authenticate('login',dict(name='trial0',password='a'),'1'))

    def test_rollback(self):
        with a.db() as c:
            c.execute("CREATE TRIGGER stop BEFORE DELETE ON bootstrap BEGIN SELECT RAISE(ABORT,'test'); END")
        with self.assertRaises(sqlite3.Error):
            self.claim()
        with a.db() as c:
            self.assertFalse(c.execute('SELECT 1 FROM users').fetchone())
            self.assertTrue(c.execute('SELECT 1 FROM bootstrap').fetchone())

    def test_listing(self):
        self.claim()
        self.assertNotIn('names',a.public_state())
        a.manage(dict(action='registration',open=True))
        a.authenticate('register',dict(name='member',password='xyz'),'other')
        self.assertNotIn('names',a.public_state())
        a.manage(dict(action='active',id=2))
        self.assertEqual(a.public_state()['names'],['member','trial0'])
        a.manage(dict(action='listing',open=False))
        self.assertNotIn('names',a.public_state())
        a.manage(dict(action='listing',open=True))
        a.manage(dict(action='blocked',id=2))
        self.assertNotIn('names',a.public_state())
