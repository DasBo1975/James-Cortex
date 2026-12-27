import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
from james import companion as cp


class TestReporting(unittest.TestCase):
    def test_isolation(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(cp.Publisher,'start') as start:
            core=NS(settings=NS(last={}),databases=NS(saved={}),
                    registry=NS(config={'servers':[dict(id='abc',name='secret')]}),
                    sources=NS(servers={'def':dict(kind='hub',name='secret',total=5,tools={'secret':1},labels={'secret':{'group':'secret'}})}))
            broker=NS(core=core,config=dict(host='secret',password='secret'))
            file=Path(folder)/'config.json'
            p=cp.Publisher(broker,file)
            self.assertFalse(p.enabled())
            self.assertRaises(ValueError,cp.script,"system.adapter.test")
            path='0_userdata.0.App.test'
            p.manage(dict(action='save',path=path,enable=True,binding=cp.binding(broker.config)))
            start.assert_called_once()
            p=cp.Publisher(broker,file)
            self.assertTrue(p.enabled())
            self.assertIn(path,p.manage(dict(action='view'))['code'])
            for r in 'ABC':
                p.record(dict(route=r,rounds=int(r!='A'),question='secret',answer='secret',total_ms=100))
                self.assertEqual(p.activity['route'],r)
            p.checked('hub','def',True)
            self.assertEqual(p.links()[-1]['approved'],1)
            self.assertEqual(p.links()[-1]['kind'],'source')
            self.assertNotIn('secret',json.dumps([p.links(),p.activity,file.read_text()]))
            broker.config['host']='other'
            self.assertFalse(p.enabled())

    def test_http_and_receipt(self):
        dest=cp.DEFAULT+'.inbox'
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def output(self,x):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(x).encode())
            def do_GET(self):
                if self.path.startswith('/objects?'):
                    return self.output({dest:dict(_id=dest,type='state',native=dict(jamesStatus=1),
                        common=dict(type='string',write=True))})
                key=self.path[5:]
                self.output(dict(_id=key,type='state',ack=True,ts=1,
                    val=cp.VERSION if key.endswith('.version') else self.server.receipt))
            def do_POST(self):
                self.server.post=(self.path,json.loads(self.rfile.read(int(self.headers['content-length']))))
                self.output({})
        with HTTPServer(('127.0.0.1',0),Handler) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                cfg=dict(host='127.0.0.1',port=server.server_port,scheme='http',authenticate=False,
                         category=None,user='',password='')
                with patch.object(cp.time,'sleep'):
                    for receipt,result in [('prior','helperNoAck'),('actual','helperOK')]:
                        server.receipt=receipt
                        packet=dict(nonce='actual')
                        self.assertEqual(cp.transmit(cfg,cp.DEFAULT,packet),result)
                        self.assertEqual(server.post,('/setValueFromBody/'+dest,packet))
            finally:
                server.shutdown()
