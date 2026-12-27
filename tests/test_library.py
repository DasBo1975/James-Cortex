import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch
from james import library, learning
from james.core import Core
from james.store import Store
from james.memory import Problem


class LibraryTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store=Store(Path(tmp.name)/'test.sqlite')
        library.initialize(self.store)
        self.me=library.Library(self.store,1,'Robin',True)
        self.other=library.Library(self.store,2,'Alex')
        self.core=Core(self.store,dict(models=[],timezone='UTC'),'')
        self.core.memory=self.me
        self.chat=None

    def turn(self,text):
        events=[]
        with patch('james.core.stream',side_effect=AssertionError('unexpected model')):
            self.core.ask(dict(chat=self.chat,question=text,model='',turn=uuid.uuid4().hex),
                          events.append,account=True)
        self.chat=self.store.chats()[0]['id']
        stats=events[-1]['stats']
        self.assertEqual(stats['rounds'],0)
        return stats['learning']

    def add(self,text,kind='personal',privacy='normal'):
        return self.me.manage(dict(action='add',text=text,kind=kind,privacy=privacy,
                                   subjects=[],topic='Demo',confirmed=True))

    def test_explicit_and_followup(self):
        self.assertEqual(self.turn('Merk dir bitte, dass ich ein Fahrrad besitze.')['pending'],'review')
        info=self.turn('Ja, bitte')
        self.assertEqual(info['status'],'verified')
        self.assertEqual(self.turn('Korrigiere das bitte.').get('pending'),'replacement')
        self.assertEqual(self.turn('Ich besitze es gemeinsam mit Kim.')['pending'],'replace')
        new=self.turn('Ja')
        self.assertEqual(new['id'],info['id'])
        row=self.me.manage(dict(action='detail',id=new['id']))
        learning.provenance(self.store,row,self.me.account)
        self.assertIn('Kim',row['original'])
        self.assertIn('Robin und Kim',row['text'])
        self.assertEqual(self.me.manage(dict(action='browse'))['total'],1)
        self.assertFalse(list(self.store.history(self.chat)))

    def test_private(self):
        d=self.add('Meine Lieblingsfarbe ist grün.',privacy='private')
        self.assertFalse(self.me.notes('Lieblingsfarbe',True,{}))
        self.assertEqual(self.turn('James, vergiss meine Erinnerung zu meiner Lieblingsfarbe.')['pending'],'remove')
        self.assertEqual(self.me.manage(dict(action='browse'))['total'],1)
        self.assertEqual(self.turn('Ja')['status'],'verified')
        self.assertEqual(self.me.manage(dict(action='browse'))['total'],0)
        with self.assertRaises(Problem):
            self.me.manage(dict(action='detail',id=d['id']))

    def test_isolated_stage(self):
        from memory_stage import rehearse
        private=self.add('Synthetic private',privacy='private')
        row=self.me.manage(dict(action='detail',id=private['id']))
        old=[dict(id=str(uuid.uuid4()),text='Legacy',metadata={'v':1}) for _ in range(7)]
        mapping={self.me.account:8}
        policy={self.me.account:dict(revision='a',rules=learning.DEFAULTS)}
        self.assertEqual(rehearse([row],old,mapping,policy),dict(active=1,legacy=7,accounts=1))
        with self.assertRaises(ValueError):
            rehearse([row],old,{},{})

    def test_consent(self):
        response=self.turn('Merk dir, dass ich selten wandere.')
        self.assertEqual(response.get('pending'),'review')
        self.turn('Nein')
        self.assertEqual(self.me.manage(dict(action='browse'))['total'],0)

    def test_relative_clause_and_choice(self):
        body='das Boot das wir aktuell reparieren und gemeinsam nutzen Nordwind heißt'
        review=self.turn('james. merke dir bitte, dass '+body)
        self.assertTrue(review['draft']['choose'])
        self.assertTrue(self.turn('Ja')['draft']['choose'])
        self.assertTrue(self.turn('Für uns beide')['draft']['common'])
        self.assertEqual(self.me.manage(dict(action='browse'))['total'],0)
        saved=self.turn('Ja, bitte')
        row=self.me.manage(dict(action='detail',id=saved['id']))
        self.assertEqual(row['text'],body)
        self.assertEqual(learning.people(row['metadata']),[])
        self.assertEqual(row['metadata']['owner'],self.me.account)
        self.assertFalse(self.other.notes('Nordwind',True,{}))

    def test_varied_requests(self):
        for ask,choice in [
                ('Hallo James! Notiere bitte: Unser Garten liegt am Hang.',True),
                ('Guten Abend, James. Kannst du dir bitte merken, dass mein Rad, das ich gerade repariere, blau ist?',False),
                ('Wir wandern gern am See. Das kannst du dir merken.',True),
                ('James – merk dir bitte, dass ich Brot und Käse mag.',False),
                ('Am liebsten lese ich Bücher, wenn es regnet. Bitte merk dir das.',False),
                ('Merke dir das Schiff, das wir zurzeit bauen, heißt Morgenrot.',True)]:
            with self.subTest(ask=ask):
                self.assertEqual(self.turn(ask)['draft']['choose'],choice)
                self.turn('Abbrechen')
        self.assertEqual(self.me.manage(dict(action='browse'))['total'],0)

    def test_ambiguity_and_transient_state(self):
        for body in ['mein Rad rot oder blau ist',
                     'ich gerne lese und spiele Tennis','wir gerade im Zug sind',
                     'mein Rad, das ich repariere, aktuell draußen steht',
                     'wir 45 Watt verbrauchen']:
            with self.subTest(body=body):
                self.assertNotIn('pending',self.turn('Merk dir, dass '+body))
                self.assertIsNone(learning.intent(self.store,self.chat,'Ja'))
        self.assertEqual(self.me.manage(dict(action='browse'))['total'],0)

    def test_series(self):
        first=self.turn('Merk dir, dass ich Tee mag und ich in Wien wohne. Ich besitze ein Rad. Ich liebe Musik.')
        self.assertEqual(first['series']['index'],0)
        saved=self.turn('Ja')
        self.assertEqual(saved['series']['index'],1)
        row=self.me.manage(dict(action='detail',id=saved['id']))
        self.assertEqual(row['metadata']['original'],'ich Tee mag')
        self.assertTrue(self.turn('Korrigieren')['editing'])
        self.assertEqual(self.turn('Ich wohne in Bern.')['pending'],'review')
        saved=self.turn('Ja, bitte')
        self.assertEqual(saved['series']['index'],2)
        self.assertIn('Bern',self.me.manage(dict(action='detail',id=saved['id']))['text'])
        self.assertEqual(self.turn('Überspringen')['series']['index'],3)
        self.turn('Abbrechen')
        self.assertIsNone(learning.intent(self.store,self.chat,'Ja'))
        self.assertEqual(self.me.manage(dict(action='browse'))['total'],2)

    def test_series_list_and_scope(self):
        self.assertNotIn('pending',self.turn('Merk dir, dass es drei Gruppen gibt. Rot und Blau.'))
        self.assertTrue(self.turn('Merk dir, dass es zwei Gruppen gibt. Rot und Blau.')['draft']['common'])
        self.assertEqual(self.turn('Ja')['status'],'verified')
        self.assertTrue(self.turn('Merk dir, dass unser Tor ist offen. Unser Auto ist rot')['draft']['choose'])
        self.assertNotIn('operation_id',self.turn('Ja'))
        self.turn('Abbrechen')
        self.assertEqual(self.me.manage(dict(action='browse'))['total'],1)

    def test_series_sensitive_and_temporary(self):
        self.turn('Merk dir: Ich mag Senf. Ich sitze gerade im Zug. Mein Passwort ist fiktiv.')
        self.assertNotIn('pending',self.turn('Ja'))
        self.assertNotIn('pending',self.turn('Überspringen'))
        self.turn('Ja')
        self.assertEqual(self.me.manage(dict(action='browse'))['total'],1)

    def test_collective_to_person(self):
        self.turn('Bitte speichere: Wir lieben lange Spaziergänge.')
        self.assertFalse(self.turn('Für Alex bitte')['draft']['choose'])
        row=self.me.manage(dict(action='detail',id=self.turn('Ja')['id']))
        self.assertEqual(learning.people(row['metadata']),['Alex'])
        self.assertEqual(row['metadata']['owner'],self.me.account)

    def test_assignment_lifecycle(self):
        ask='James, merke dir bitte, das mein aktuelles projekt das dich betrifft Demo-Core heißt'
        self.assertEqual(self.turn(ask)['draft']['subject'],'Robin')
        self.assertEqual(self.turn('Bitte für Robin zuordnen')['pending'],'review')
        self.assertEqual(self.me.manage(dict(action='browse'))['total'],0)
        saved=self.turn('Ja, bitte.')
        self.assertEqual(saved['status'],'verified')
        row=self.me.manage(dict(action='detail',id=saved['id']))
        learning.provenance(self.store,row,self.me.account)
        self.assertEqual(row['original'],ask)
        self.chat=None
        self.assertEqual(self.turn('Zeig mir meine Erinnerung zum Projekt')['id'],saved['id'])
        self.assertEqual(self.turn('Korrigiere das bitte.')['pending'],'replacement')
        self.assertEqual(self.turn('Mein Projekt heißt Demo-Zwei.')['pending'],'replace')
        self.assertEqual(self.turn('Ja')['id'],saved['id'])
        self.assertEqual(self.turn('Vergiss das bitte wieder.')['pending'],'remove')
        self.assertEqual(self.turn('Ja')['status'],'verified')
        self.assertEqual(self.me.manage(dict(action='browse'))['total'],0)

    def test_subject_is_not_account(self):
        self.me.fallback='Sample_01'
        ask='Merke dir bitte, dass ich Kakao mag.'
        self.assertEqual(self.turn(ask)['draft']['subject'],'Sample_01')
        self.assertEqual(self.turn('Nein, für Alex bitte')['draft']['subject'],'Alex')
        saved=self.turn('Ja')
        row=self.me.manage(dict(action='detail',id=saved['id']))
        self.assertEqual(learning.people(row['metadata']),['Alex'])
        self.assertEqual(row['metadata']['reported_by'],'Sample_01')
        self.assertEqual(row['text'],'Alex mag Kakao.')
        self.assertEqual(self.other.manage(dict(action='browse'))['total'],0)
        self.assertFalse(self.other.notes('Kakao',True,{}))
        self.chat=None
        self.core.memory=self.other
        self.assertEqual(self.turn(ask)['draft']['subject'],'Alex')
        self.turn('Nein, danke')
        self.assertEqual(self.other.manage(dict(action='browse'))['total'],0)

    def test_draft_boundaries(self):
        self.turn('Merk dir, dass ich Kakao mag.')
        self.assertIsNone(learning.intent(self.store,None,'Ja'))
        self.turn('Abbrechen')
        self.assertIsNone(learning.intent(self.store,self.chat,'Ja'))
        self.turn('Merke dir, das ich Kakao mag')
        self.me.fallback='NewProfile'
        self.assertEqual(self.turn('Ja')['status'],'unconfirmed')
        self.assertEqual(self.me.manage(dict(action='browse'))['total'],0)
        stats={}
        answer=learning.run(self.store,self.me,self.chat,'Ja',('confirm',''),False,uuid.uuid4().hex,stats)
        self.assertIn('Für wen',answer)
        self.assertEqual(stats['learning']['status'],'no_identity')

    def test_interruption(self):
        self.turn('Merk dir, dass ich Kakao mag.')
        ident=uuid.uuid4().hex
        self.store.begin(self.chat,'','Andere Frage',ident,None)
        self.store.finish(ident,'Andere Antwort','done',{})
        self.assertEqual(self.turn('Ja')['pending'],'review')
        self.assertEqual(self.me.manage(dict(action='browse'))['total'],0)
        self.assertEqual(self.turn('Ordne das Alex zu')['draft']['subject'],'Alex')
        self.turn('Bitte nicht speichern')
        self.assertIsNone(learning.intent(self.store,self.chat,'Ja'))
        self.assertEqual(self.me.manage(dict(action='browse'))['total'],0)

    def test_shared(self):
        self.add('Musterkoffer ist rot')
        h=self.add('Musterkoffer im Keller','house')
        self.add('Musterkoffer aufklappen','solution')
        self.assertNotIn('rot',self.other.notes('Musterkoffer',True,{}))
        public=self.me.notes('Musterkoffer',False,{})
        self.assertIn('Keller',public)
        self.assertIn('aufklappen',public)
        self.assertNotIn('rot',public)
        self.assertIn('rot',self.me.notes('Musterkoffer',True,{}))
        with self.assertRaises(Problem):
            self.other.manage(dict(action='delete',id=h['id'],revision=h['revision'],confirmed=True))
        self.assertFalse(self.me.notes('fremdeswort',True,{}))
        self.assertFalse(self.me.notes('Musterkoffer',True,{},dict(personal='off',solution='off')))

    def test_pages_and_revision(self):
        for i in range(26):
            d=self.add('Beispiel '+str(i))
        self.assertEqual(len(self.me.manage(dict(action='browse',page=2))['items']),1)
        self.assertEqual(self.me.manage(dict(action='browse',query='Beispiel 25'))['total'],1)
        with self.assertRaises(Problem):
            self.me.manage(dict(action='delete',id=d['id'],revision=str(uuid.uuid4()),confirmed=True))
        self.assertEqual(self.other.manage(dict(action='browse'))['total'],0)
        with self.assertRaises(Problem):
            self.add('Beispiel 25')

    def test_confirmed_meaning_and_rare_terms(self):
        self.core.settings.general['name']='Nova'
        original='Hallo Nova, kannst du dir bitte merken, dass das neue Vorhaben, an dem ich arbeite und dich betrifft, Nordwind heißt.'
        self.assertEqual(self.turn(original)['pending'],'review')
        ident=self.turn('Ja')['id']
        r=self.me.manage(dict(action='detail',id=ident))
        self.assertEqual(r['metadata']['original'],original)
        self.assertIn('Robin arbeitet',r['text'])
        self.assertIn('Nova betrifft',r['text'])
        self.assertNotIn('dich',r['text'])
        for t in ('Die Fähre heißt Möwe.', 'Die aktuelle Farbe heißt Ocker.', 'Das Schiff heißt Polar.'):
            self.add(t)
        for q in ['Was entwickle ich derzeit?', 'Woran arbeite ich?', 'Wie heißt mein Projekt?',
                  'Was ist mein Projket?', 'Was ist mein Vorhabne?', 'Welche Anwendung entwickle ich?']:
            stats={}
            text=self.me.notes(q,True,stats)
            self.assertIn('Nordwind',text,q)
            self.assertNotIn('Hallo Nova',text)
            self.assertEqual(stats['memory_count'],1)
        for q in ['Wie ist das aktuelle Wetter?', 'Wie heißt meine Lieblingsstadt?']:
            self.assertNotIn('Nordwind',self.me.notes(q,True,{}))
        self.assertFalse(self.other.notes('Nordwind',True,{}))
        self.assertFalse(self.me.notes('Nordwind',False,{}))
        self.assertFalse(self.me.notes('Nordwind',True,{},dict(personal='off')))
        self.chat=None
        self.assertEqual(self.turn('Was entwickle ich derzeit?')['status'],'found')
        self.chat=None
        self.assertEqual(self.turn('Wie heißt das Vorhaben, das dich betrifft?')['status'],'found')
        self.assertIn('Nur thematisch verwandt',self.me.notes('Woran arbeiten wir zusammen?',True,{}))

    def test_reservations(self):
        for fact in ['ich glaube, dass es schneit','ich vielleicht nach Oslo ziehe','wir im Moment verreist sind',
                     'ob ich im Mai verreise','wir wahrscheinlich im Juli umziehen']:
            self.assertNotIn('pending',self.turn('Merke dir bitte, dass '+fact))
            self.assertIsNone(learning.intent(self.store,self.chat,'Ja'))
        self.assertEqual(self.me.manage(dict(action='browse'))['total'],0)

    def test_relation_and_rollback(self):
        self.turn('Merke dir, dass wir gerne am See wandern.')
        self.turn('Für Robin und Alex')
        info=self.turn('Ja')
        r=self.me.manage(dict(action='detail',id=info['id']))
        self.assertEqual(learning.people(r['metadata']),['Robin','Alex'])
        self.assertFalse(self.other.notes('wandern',True,{}))
        self.turn('Merk dir, dass meine Lieblingsfarbe violett ist.')
        old=self.turn('Ja')
        frame=('question','old',{'memory_refs':[old]},[],False)
        self.assertTrue(list(self.me.current_history([frame],True,learning.DEFAULTS)))
        self.turn('Merk dir, dass meine Lieblingsfarbe orange ist.')
        self.assertEqual(self.turn('Ja')['pending'],'replace')
        new=self.turn('Ja')
        self.assertEqual(new['id'],old['id'])
        self.assertNotEqual(new['revision'],old['revision'])
        self.assertFalse(list(self.me.current_history([frame],True,learning.DEFAULTS)))
        self.assertNotIn('violett',self.me.notes('Lieblingsfarbe',True,{}))
        self.assertIn('orange',self.me.notes('Lieblingsfarbe',True,{}))
        self.turn('Vergiss das bitte')
        self.assertEqual(self.turn('Ja')['status'],'verified')
        self.assertFalse(self.me.notes('Lieblingsfarbe',True,{}))
        with self.store.db() as db:
            self.assertFalse(db.execute('SELECT 1 FROM memory_terms WHERE entry=?',(old['id'],)).fetchone())

    def test_server_unavailable(self):
        self.core._models={'absent':dict(id='absent',label='Test',endpoint='https://invalid.invalid',
                            upstream='test',context=16384,max_output=128)}
        def ask(q):
            events=[]
            self.core.ask(dict(chat=None,question=q,model='absent',turn=uuid.uuid4().hex,limit=64),events.append,account=True)
            return events[-1]
        self.add('Das Fahrrad ist blau.')
        with patch('james.core.stream',side_effect=ConnectionRefusedError()) as stream:
            self.assertEqual(ask('Erzähl eine Geschichte.')['state'],'error')
            self.assertEqual(ask('Erinnerst du dich an mein Velo?')['stats']['learning']['matches'],1)
            self.assertEqual(ask('Notiere bitte, dass ich gerne schwimme.')['stats']['rounds'],0)
            self.assertEqual(stream.call_count,1)

    def test_weights_and_privacy(self):
        self.add('Birnen Pflaumen Feigen')
        self.add('Birnen Aprikosen')
        self.add('Aprikosen Mandel')
        self.add('Birnen Kirschen')
        self.add('Feigen privat',privacy='private')
        self.add('Birnen Kirschen','house')
        r=self.me.call('manage','POST','/search',dict(query='Birnen Feigen'))
        self.assertIn('Feigen',r['items'][0]['text'])
        self.assertNotIn('privat',str(r))
        self.assertEqual(self.me.notes('Birnen',True,{}).count('Birnen Kirschen'),1)

    def test_scoped_http_and_no_cross_topic_conflict(self):
        for value in ('meine Lieblingsfarbe blau ist','mein Fahrrad rot ist'):
            self.turn('Merke dir bitte, dass '+value)
            self.assertEqual(self.turn('Ja')['status'],'verified')
        self.core._models={'offline':dict(id='offline',label='Test',endpoint='http://invalid.invalid',
                            upstream='test',context=16384,max_output=128)}
        def ask(q):
            events=[]
            self.core.ask(dict(chat=None,question=q,model='offline',turn=uuid.uuid4().hex,limit=64),events.append,account=True)
            return events[-1]['stats']
        bodies=[]
        def sample(url,key,body,job,metric):
            bodies.append(body)
            metric['finish']='stop'
            yield 'OK.'
        with patch('james.core.stream',sample):
            self.assertEqual(ask('Welche Farbe hat mein Fahrrad?')['learning']['matches'],1)
            self.assertEqual(ask('Wie ist mein Fahrrad?')['rounds'],0)
            self.assertTrue(ask('Erkläre das Fahrrad.').get('personal_memory_blocked'))
            self.assertEqual(len(bodies),1)
            self.assertNotIn('Robins',str(bodies[0]))
            self.assertNotIn('rot',str(bodies[0]))

    def test_rules(self):
        learning.policy(self.store,dict(revision='0',confirmed=True,author='Sam',
                         rules=dict(learning.DEFAULTS,preference='off')))
        self.assertEqual(self.me.author,'Sam')
        self.assertEqual(self.turn('Merk dir, dass ich grünen Tee mag.')['status'],'disabled')
        self.assertEqual(self.me.manage(dict(action='browse'))['total'],0)
