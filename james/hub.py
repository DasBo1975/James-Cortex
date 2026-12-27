"""Fixed, authenticated MCPHub connection. No redirects, retries or generic URLs."""
from .site import VALUES
from . import VERSION
import http.client
import json
import re
import ssl
import subprocess
import time
import uuid
from pathlib import Path


class Unclear(Exception):
    pass


class Denied(Exception):
    pass


class Failed(Exception):
    pass


def parse(raw):
    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise Unclear()
        return dict(pairs)
    return json.loads(raw, object_pairs_hook=unique)


def decode(raw, mime, ident):
    if mime == 'text/event-stream':
        frames = raw.decode().replace('\r\n','\n').split('\n\n')
        items = [parse(data) for frame in frames
                 if (data := '\n'.join(line[5:].strip() for line in frame.splitlines()
                                       if line.startswith('data:')))]
    elif mime == 'application/json':
        items = [parse(raw)]
    else:
        raise Unclear()
    if len(items) != 1 or not isinstance(items[0], dict):
        raise Unclear()
    item = items[0]
    if item.get('jsonrpc') != '2.0' or item.get('id') != ident:
        raise Unclear()
    if 'error' in item:
        if item['error'].get('code') in (-32601, -32001, -32003):
            raise Denied()
        raise Failed()
    if not isinstance(item.get('result'), dict):
        raise Unclear()
    return item['result']


class Hub:
    def __init__(self, credentials, job, endpoint=None):
        self.endpoint=endpoint or {}
        self.job = job
        self.timings=[]
        self.office=False
        self.sign_key=Path(credentials)/'office-sign'
        self.ctx = ssl.create_default_context(cafile=str(Path(credentials)/'hub-ca'))
        self.headers = {'Authorization':'Bearer '+(Path(credentials)/'hub-key').read_text().strip(),
                        'Content-Type':'application/json','Accept':'application/json, text/event-stream'}
        self.deadline = time.monotonic() + 22

    def rpc(self, method, params=None):
        left = self.deadline - time.monotonic()
        if left <= 0 or self.job.cancelled.is_set():
            raise Unclear()
        payload = {'jsonrpc':'2.0', 'method':method}
        if params is not None:
            payload['params'] = params
        if not method.startswith('notifications/'):
            payload['id'] = uuid.uuid4().hex
        conn = self.target.connect(min(15,left),self.ctx) if hasattr(self,'target') else http.client.HTTPSConnection(self.endpoint.get('host',VALUES.get('hub','')),self.endpoint.get('port',443),context=self.ctx,timeout=min(15,left))
        started=time.monotonic()
        connected=None
        try:
            conn.connect()
            connected=round((time.monotonic()-started)*1000)
            self.job.sock = conn.sock
            if self.job.cancelled.is_set():
                raise Unclear()
            conn.request('POST',self.endpoint.get('path',VALUES.get('hub_path','')),json.dumps(payload).encode(), self.headers)
            with conn.getresponse() as res:
                if res.status in (401,403):
                    raise Denied()
                if res.status >= 500 or res.status == 408:
                    raise Unclear()
                if res.status not in (200,202,204):
                    raise Failed()
                if 'id' not in payload:
                    return
                maximum=2097152  # bounded in-memory transport for this single-slot service
                raw = res.read(maximum+1)
                if len(raw) > maximum:
                    raise Unclear()
                item = decode(raw,res.headers.get_content_type(),payload['id'])
                if method=='initialize':
                    sid = res.getheader('Mcp-Session-Id')
                    if sid:
                        self.headers['Mcp-Session-Id'] = sid
                    protocol=item['protocolVersion']
                    if protocol not in ('2024-11-05','2025-03-26','2025-06-18','2025-11-25'):
                        raise Unclear()
                    self.headers['MCP-Protocol-Version']=protocol
                return item
        finally:
            self.job.sock = None
            conn.close()
            if method!='tools/call':
                self.timings.append(dict(method=method,connect_ms=connected,ms=round((time.monotonic()-started)*1000)))

    def sign(self,turn,value):
        if not self.office or type(value)!=bool or not re.fullmatch('[a-f0-9]{32}',turn):
            raise Denied()
        issued=int(time.time())
        payload=f'{OFFICE}|{turn}|{issued}|{int(value)}'.encode()
        sig=subprocess.run(['/usr/bin/openssl','dgst','-sha256','-sign',str(self.sign_key)],
                           input=payload,capture_output=True,timeout=2,check=True)
        return dict(turn=turn,issued=issued,value=value,signature=sig.stdout.hex())

    def catalog(self):
        self.rpc('initialize',dict(protocolVersion='2025-06-18',capabilities={},
                                   clientInfo=dict(name='james-core', version=VERSION)))
        self.rpc('notifications/initialized')
        result = self.rpc('tools/list',{})
        cursors=set()
        while cursor:=result.get('nextCursor'):
            if cursor in cursors:
                raise Unclear()
            cursors.add(cursor)
            page=self.rpc('tools/list',{'cursor':cursor})
            result['tools'].extend(page['tools'])
            result['nextCursor']=page.get('nextCursor')
        names = [t['name'] for t in result['tools']]
        if len(names) != len(set(names)):
            raise Unclear()
        self.origins={}
        for t in result['tools']:
            meta=t.get('_meta') or {}
            for field in ('sourceName','serverName','providerName'):
                label=meta.get(field)
                if isinstance(label,str) and label.strip():
                    self.origins[t['name']]=label.strip()
                    break
        self.readonly={t['name'] for t in result['tools']
                       if t.get('annotations',{}).get('readOnlyHint') is True}
        self.descriptions={t['name']:t.get('description','') for t in result['tools']}
        self.schemas={t['name']:t.get('inputSchema',{}) for t in result['tools']
                      if t.get('annotations',{}).get('readOnlyHint') is not False
                      and not t.get('annotations',{}).get('destructiveHint',False)
                      and not (t.get('_meta') or {}).get('destructive')
                      and not (t.get('_meta') or {}).get('confirmRequired')}
        self.office=bool(OFFICE) and SWITCH_TOOL in names and self.sign_key.is_file() and 'iobroker-local-ki-get_states' in self.schemas
        self.schemas.pop(SWITCH_TOOL,None)
        return set(self.schemas)

    def call(self, name, args):
        schema=getattr(self,'schemas',{}).get(name)
        if not schema:
            raise Denied()
        validate(schema,args)
        result = self.rpc('tools/call',dict(name=name,arguments=args))
        if result.get('isError') is True:
            raise Failed()
        if result.get('isError', False) is not False:
            raise Unclear()
        if 'structuredContent' in result:
            data=result.get('structuredContent')
            if not isinstance(data,dict):
                raise Unclear()
            return data
        content = result.get('content')
        if not isinstance(content, list) or len(content)!=1 or content[0].get('type')!='text':
            raise Unclear()
        text=content[0]['text']
        if not isinstance(text,str):
            raise Unclear()
        try:
            data=parse(text)
        except json.JSONDecodeError:
            if not text.strip() or text.lstrip().startswith(('{','[')):
                raise Unclear()
            return text
        if isinstance(data,dict) and 'ok' in data:
            if data['ok'] is not True:
                raise Failed()
            data = data['data']
        return data

def validate(schema,value):
    """Validate the constructs in the deployed read contracts before sending."""
    kind=schema.get('type')
    if 'enum' in schema and value not in schema['enum']:
        raise Denied()
    if kind=='object':
        props=schema.get('properties',{})
        if not isinstance(value,dict) or set(value)-set(props) or set(schema.get('required',[]))-set(value):
            raise Denied()
        for k,v in value.items():
            validate(props[k],v)
    elif kind=='array':
        if not isinstance(value,list) or not schema.get('minItems',0)<=len(value)<=schema.get('maxItems',len(value)):
            raise Denied()
        for v in value:
            validate(schema['items'],v)
    elif kind=='string':
        if not isinstance(value,str) or not schema.get('minLength',0)<=len(value)<=schema.get('maxLength',len(value)):
            raise Denied()
        if 'pattern' in schema and not re.fullmatch(schema['pattern'],value):
            raise Denied()
        if schema.get('format')=='uuid' and not re.fullmatch('[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}',value):
            raise Denied()
    elif kind in ('integer','number'):
        if type(value) not in ((int,) if kind=='integer' else (int,float)) or not schema.get('minimum',value)<=value<=schema.get('maximum',value):
            raise Denied()
    elif kind!='boolean' or type(value)!=bool:
        raise Denied()


OFFICE=VALUES.get('office','')
SWITCH_TOOL=VALUES.get('switch_tool','')


if OFFICE:
    from .site_private import office_request, operate
else:
    def office_request(question):
        return None

    def operate(*args):
        raise Denied()
