"""Only the standalone handler on loopback with temporary, synthetic accounts."""
import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from james import standalone as app, accounts


class WebRoles(unittest.TestCase):
    def test_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            with patch.multiple(app,ROOT=root,CONFIG=root/'setup.json',BROKER=root/'io.json'), patch.object(accounts,'DB',root/'accounts.sqlite'):
                accounts.initialize()
                accounts.attempts.clear()
                cfg=dict(name='Example',zone='UTC',language='en')
                accounts.authenticate('claim',dict(name='trial',password='x'),'local')
                app.save(app.CONFIG,cfg)
                with app.ThreadingHTTPServer(('127.0.0.1',0),app.Web) as server:
                    server.authority='127.0.0.1:'+str(server.server_port)
                    server.lab_token=None
                    server.members={}
                    app.open_core(server,cfg)
                    thread=threading.Thread(target=server.serve_forever,daemon=True)
                    thread.start()
                    def call(path,cookie='',data=None,status=200):
                        client=http.client.HTTPConnection(server.authority,timeout=6)
                        try:
                            headers={'Content-Type':'application/json','Origin':'https://'+server.authority,'Cookie':cookie}
                            client.request('GET' if data is None else 'POST','/api/'+path,None if data is None else json.dumps(data),headers)
                            resp=client.getresponse()
                            self.assertEqual(resp.status,status,path)
                            body=json.loads(resp.read())
                            if path=='login':
                                return resp.getheader('Set-Cookie').split(';')[0]
                            return body
                        finally:
                            client.close()
                    try:
                        admin=call('login',data=dict(name='trial',password='x'))
                        self.assertTrue(call('info',admin)['devices'])
                        self.assertEqual(call('models',admin,dict(action='view'))['servers'],[])
                        self.assertEqual(call('accounts',admin,dict(action='blocked',id=1))['problem'],'lastAdmin')
                        call('accounts',admin,dict(action='create',role='member',name='demo',password='x'))
                        self.assertEqual(call('devices',admin,dict(action='list'))['points'],[])
                        from james.selection import Selection
                        inventory=Selection(server.core.store,None)
                        point=dict(key='key',id='private.id',target='physical.id',role='switch',
                                   writable=True,type='boolean',unit=None)
                        grant=dict(device='d1',room='Example',name='Lamp',function='Power',
                                   aliases=[],read=True,write=True,dim=False)
                        inventory._save(0,{'key':dict(point=point,grant=grant)})
                        user=call('login',data=dict(name='demo',password='x'))
                        self.assertTrue(call('info',user)['devices'])
                        self.assertEqual(accounts.access(2),'control')
                        shared=call('devices',user,dict(action='list'))
                        self.assertEqual(shared['rooms'],['Example'])
                        self.assertTrue(shared['points'][0]['write'])
                        self.assertNotIn('private.id',json.dumps(shared))
                        self.assertNotIn('physical.id',json.dumps(shared))
                        self.assertTrue(call('devices',user,dict(action='list'))['readonly'])
                        call('devices',user,dict(action='sync'),403)
                        call('memory',user,dict(action='add',kind='solution',text='Do not share',confirmed=True),403)
                        call('ask',user,dict(model='foreign'),403)
                        call('settings',user,{},403)
                        call('profile',user,status=401)
                        call('personal',user,dict(language='de',id=1),400)
                        call('personal',user,dict(language='xx'),400)
                        view=call('personal',user,dict(language='de'))
                        self.assertEqual(view['general'],dict(cfg,language='de'))
                        self.assertFalse(view['items'])
                        self.assertEqual(view['personal']['devices'],'control')
                        self.assertEqual(call('settings',admin)['general'],cfg)
                        self.assertEqual(call('settings',user)['personal']['language'],'de')
                        call('accounts',admin,dict(action='edit',id=2,name='demo',role='member',devices='none'))
                        user=call('login',data=dict(name='demo',password='x'))
                        self.assertFalse(call('info',user)['devices'])
                        call('devices',user,dict(action='list'),403)
                        call('accounts',admin,dict(action='edit',id=2,name='demo',role='member',devices='read'))
                        user=call('login',data=dict(name='demo',password='x'))
                        self.assertEqual(call('settings',user)['personal']['devices'],'read')
                        self.assertEqual(accounts.access(2),'read')
                        self.assertFalse(call('devices',user,dict(action='list'))['points'][0]['write'])
                        self.assertEqual(call('progress',user,dict(turn='unknown')),{})
                        for path in ('devices','broker','accounts','models','sources'):
                            call(path,user,{},403)
                        before=server.members[2]
                        def create(store,n):
                            turn=str(n)*32
                            key=store.begin(None,'','Example',turn)
                            store.finish(turn,'Hidden word','done',{})
                            return key
                        own=[create(before.store,n) for n in (1,2,3)]
                        foreign=create(server.core.store,4)
                        self.assertEqual(set(call('conversations',user,dict(action='search',query='hidden WORD'))['ids']),set(own))
                        versions={r['id']:r['version'] for r in call('info',user)['chats']}
                        self.assertNotIn(foreign,versions)
                        first={own[0]:versions[own[0]]}
                        cmd=dict(action='remove',snapshot=first)
                        call('conversations',user,cmd,409)
                        cmd['confirmed']=True
                        call('conversations',user,dict(cmd,snapshot={**first,foreign:'0'}),409)
                        self.assertEqual(len(before.store.chats()),3)
                        self.assertEqual(call('conversations',user,cmd)['removed'],1)
                        versions.pop(own[0])
                        self.assertEqual(call('conversations',user,dict(cmd,snapshot=versions))['removed'],2)
                        self.assertFalse(before.store.chats())
                        self.assertEqual(server.core.store.get(foreign)['title'],'Example')
                        call('accounts',admin,dict(action='edit',id=2,name='demo',role='admin',devices='read'))
                        call('info',user,status=401)
                        user=call('login',data=dict(name='demo',password='x'))
                        self.assertTrue(call('info',user)['devices'])
                        self.assertIs(before,server.members[2])
                        self.assertIsNot(before,server.core)
                        self.assertIsNot(before.profile,server.core.profile)
                        new=dict(cfg,name='Shared')
                        call('settings',user,new)
                        self.assertEqual(call('settings',admin)['general'],new)
                        self.assertEqual(call('settings',user)['general']['language'],'de')
                        self.assertEqual(call('personal',user,dict(language=None))['general'],new)
                        self.assertTrue(call('info',user)['memory'])
                        private=call('memory',user,dict(action='add',kind='personal',privacy='private',
                                     topic='Demo',subjects=['Robin'],text='Synthetic only',confirmed=True))
                        self.assertTrue(private['confirmed'])
                        self.assertEqual(call('memory',admin,dict(action='browse',area='active'))['total'],0)
                        call('memory',admin,dict(action='detail',id=private['id']),409)
                        call('memory',admin,dict(action='delete',id=private['id'],revision=private['revision'],confirmed=True),409)
                        self.assertEqual(call('memory',user,dict(action='detail',id=private['id']))['text'],'Synthetic only')
                        self.assertEqual(call('devices',user,dict(action='list'))['rooms'],['Example'])
                    finally:
                        server.shutdown()
                        thread.join()
                        accounts.sessions.clear()
