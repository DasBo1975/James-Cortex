import unittest
from unittest.mock import patch
from james import companion as cp
from james.direct import client, Simple, AuthenticationFailed, Denied, Unclear
from james.websocket_io import Web


class TransportTest(unittest.TestCase):
    cfg=dict(host='example.test',port=8087,user='',password='',category='enum.trial',authenticate=False)

    def test_existing_and_swap(self):
        old=client(self.cfg)
        self.assertIs(type(old),Simple)
        other=dict(self.cfg,port=8082,transport='ws',identity_port=8087,alternate=self.cfg)
        ws=client(other)
        self.assertIs(type(ws),Web)
        self.assertEqual(cp.binding(other),cp.binding(self.cfg))
        with patch.object(Simple,'object',lambda _,n:dict(type='enum',common=dict(members=['lab.lamp']))
                if n=='enum.trial' else dict(type='state',common=dict(type='boolean',role='switch',read=True))), \
             patch.object(Web,'object',Simple.object):
            self.assertEqual(old.snapshot(),ws.snapshot())
        self.assertIs(cp.Publisher.endpoint(None,other,'simple',None),self.cfg)
        self.assertIs(cp.Publisher.endpoint(None,other,'follow',None),other)
        self.assertRaises(ValueError,cp.Publisher.endpoint,None,self.cfg,'ws',0)

    def test_no_password_over_ws_and_no_admin(self):
        with self.assertRaises(AuthenticationFailed):
            client(dict(self.cfg,transport='ws',scheme='http',authenticate=True,user='demo',password='trial'))
        with self.assertRaises(Denied):
            client(dict(self.cfg,transport='ws',authenticate=True,user='admin',password='trial'))

    def test_write_never_replayed(self):
        api=client(dict(self.cfg,transport='ws'))
        with patch.object(api,'_open'),patch.object(api,'_exchange',side_effect=TimeoutError) as rpc:
            self.assertRaises(TimeoutError,api.write,'lab.lamp',False)
            rpc.assert_called_once_with('setState','lab.lamp',dict(val=False,ack=False))

    def test_ack_requires_server_receipt(self):
        api=client(dict(self.cfg,transport='ws'))
        with patch.object(api,'call',return_value='other.point'):
            with self.assertRaises(Unclear):
                api.write('lab.lamp',False)

    def test_explicit_admin_needs_consent_and_tls(self):
        for kind in ('standalone','ws','socketio','simple'):
            cfg=dict(self.cfg,transport=kind,authenticate=True,user='admin',password='synthetic')
            self.assertRaises(Denied,client,cfg)
            self.assertRaises(Denied,client,dict(cfg,allow_admin=True,scheme='http'))
            self.assertTrue(client(dict(cfg,allow_admin=True)).tls.check_hostname)

    def test_no_retry_after_failed_login(self):
        for kind in ('standalone','ws','socketio'):
            api=client(dict(self.cfg,transport=kind,authenticate=True,user='example',password='synthetic'))
            with patch('http.client.HTTPSConnection') as conn:
                conn.return_value.getresponse.return_value.status=401
                self.assertRaises(AuthenticationFailed,api._login)
                conn.return_value.request.assert_called_once()
                self.assertEqual(conn.return_value.request.call_args.args[1],
                                 '/oauth/token' if kind=='standalone' else '/login')

    def test_category_boundary_before_read(self):
        from james.direct import Direct
        from unittest.mock import Mock
        for kind in ('standalone','ws','socketio','simple'):
            api=client(dict(self.cfg,transport=kind,context_enabled=True))
            members=['demo.0.alias','demo.0.hidden']
            raw=dict(type='boolean',role='switch',write=True,read=True)
            def lookup(i):
                if i==api.category:
                    return dict(type='enum',common=dict(members=members.copy()))
                return dict(type='state',common=dict(raw,alias=dict(id='demo.0.source')) if i==members[0] else raw)
            api.object=lookup
            api.state=Mock(side_effect=AssertionError)
            point=api.snapshot()[members[0]]
            grants={point['key']:dict(read=True,write=False,device='lamp',room='',name='Lamp',aliases=[],function='state')}
            direct=Direct(api,None,grants,1,None)
            self.assertEqual(len(direct.dispatch('catalog')['points']),1)
            wire=direct.research()['get_states']
            for name in ('demo.0.other','demo.0.hidden','demo.0.source','system.certificates'):
                self.assertRaises(Denied,direct.call,wire,dict(ids=[name]))
            members.clear()
            self.assertRaises(Denied,direct.call,wire,dict(ids=['demo.0.alias']))
            api.state.assert_not_called()
