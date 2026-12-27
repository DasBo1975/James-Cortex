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
