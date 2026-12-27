"""Disposable local MCP fixture. Supply a test TLS certificate. No external dependencies."""
import json
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import ssl,sys,os


class Station(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def do_POST(self):
        if self.path!='/mcp' or self.client_address[0]!=self.server.server_address[0]:
            return self.send_error(403)
        if self.server.required and self.headers.get('Authorization')!='Bearer '+self.server.required:
            return self.send_error(401)
        body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        method=body['method']
        if method=='initialize':
            result=dict(protocolVersion='2025-06-18',capabilities={'tools':{}},
                        serverInfo=dict(name=self.server.station,version='1'))
        elif method=='notifications/initialized':
            self.send_response(202)
            self.end_headers()
            return
        elif method=='tools/list':
            empty=dict(type='object',properties={})
            result=dict(tools=[
                dict(name='sample.report',_meta={'sourceName':'Science'} if self.server.required else {},description='Return a calibration reading for a sample.',
                     annotations=dict(readOnlyHint=True,destructiveHint=False),
                     inputSchema=dict(type='object',properties={'sample':dict(type='string',description='Sample ID')},
                                      required=['sample'])),
                dict(name='get_states',description='Unclassified operation',inputSchema=empty),
                dict(name='get_report',description='Conflicting declaration',inputSchema=empty,
                     annotations=dict(readOnlyHint=True,destructiveHint=True))])
        elif method=='tools/call' and body['params']['name']=='sample.report':
            value=body['params']['arguments']['sample']
            result=dict(content=[dict(type='text',text=self.server.station+' / '+value)])
        else:
            return self.send_error(400)
        data=json.dumps(dict(id=body['id'],jsonrpc='2.0',result=result)).encode()
        self.send_response(200)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__=='__main__':
    _,host,port,station,cert,key=sys.argv
    with ThreadingHTTPServer((host,int(port)),Station) as server:
        server.station=station
        server.required=os.getenv('TEST_BEARER')
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert,key)
        server.socket=ctx.wrap_socket(server.socket,server_side=True)
        server.serve_forever()
