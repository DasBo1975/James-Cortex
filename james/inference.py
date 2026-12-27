"""llama.cpp adapter. Collect proposals only, never dispatch fragments."""
import http.client
import json
import socket
import threading
import time
from .model_transport import open_model, release


class Job:
    def __init__(self, ident):
        self.id = ident
        self.cancelled = threading.Event()
        self.sock = None

    def stop(self):
        self.cancelled.set()
        sock = self.sock
        if sock:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def stream(url, key, payload, job, stats):
    u, conn = open_model(url)
    headers = {'Content-Type': 'application/json', 'Accept': 'text/event-stream'}
    if key:
        headers['Authorization'] = 'Bearer ' + key
    start = time.monotonic()
    try:
        conn.connect()
        job.sock = conn.sock
        job.sock.settimeout(getattr(url,'timeout',180))
        if job.cancelled.is_set():
            return
        native=getattr(url,'api',None)=='ollama'
        path=u.path
        options=dict(getattr(url,'options',{}))
        if native:
            payload=dict(model=payload['model'],messages=payload['messages'],stream=True,
                         options=dict(num_predict=payload['max_tokens'],**options))
            headers['Accept']='application/x-ndjson'
        elif hasattr(url,'api'):
            fields=['model','messages','stream','max_tokens']
            if getattr(url,'read_tools',False) and payload.get('tools'):
                fields.extend(['tools','tool_choice'])
            payload={k:payload[k] for k in fields}
            if options.pop('usage',False):
                payload['stream_options']={'include_usage':True}
            payload.update(options)
            if url.no_load:
                path+='?autoload=false'
        conn.request('POST',path,json.dumps(payload).encode(),headers)
        stats['sent_ms']=round((time.monotonic()-start)*1000)
        with conn.getresponse() as res:
            stats['headers_ms']=round((time.monotonic()-start)*1000)
            stats['http'] = res.status
            if native and res.status==200:
                for line in iter(lambda:res.readline(262145),b''):
                    if job.cancelled.is_set():
                        return
                    if len(line)>262144:
                        raise ValueError('frame')
                    data=json.loads(line)
                    if data.get('error'):
                        raise ValueError('backend')
                    part=data.get('message',{}).get('content','')
                    if part:
                        stats.setdefault('first_ms',round((time.monotonic()-start)*1000))
                        yield part
                    if data.get('done') is True and 'first_ms' in stats:
                        stats['finish']=data.get('done_reason') or 'stop'
                        for field,target in [('prompt_eval_count','prompt_tokens'),('eval_count','completion_tokens')]:
                            if type(data.get(field)) is int:
                                stats[target]=data[field]
                        return
                raise ValueError('incomplete')
            if res.status != 200 or res.headers.get_content_type() != 'text/event-stream':
                raise ValueError('backend')
            while not job.cancelled.is_set():
                line = res.readline(262145)
                if not line or len(line) > 262144:
                    raise ValueError('stream')
                if not line.startswith(b'data:'):
                    continue
                data = line[5:].strip()
                if data == b'[DONE]':
                    if stats.get('finish') not in ('stop', 'length','tool_calls') or 'first_ms' not in stats:
                        raise ValueError('incomplete')
                    return
                if not data:
                    continue
                event = json.loads(data)
                if event.get('error'):
                    raise ValueError('model')
                for group, fields in [('timings', ('prompt_n','cache_n','predicted_n',
                                                   'prompt_ms','predicted_ms','predicted_per_second')),
                                      ('usage', ('prompt_tokens','completion_tokens'))]:
                    for field in fields:
                        val = (event.get(group) or {}).get(field)
                        if type(val) in (float, int) and 0 <= val < 1e10:
                            stats[field] = round(val, 2)
                for choice in event.get('choices') or ():
                    delta = choice.get('delta') or {}
                    if delta.get('function_call'):
                        raise ValueError('legacy call')
                    for call in delta.get('tool_calls') or ():
                        idx = call.get('index')
                        if (not payload.get('tools') or type(idx) is not int or idx < 0
                                or call.get('type','function')!='function' or choice.get('index',0)!=0):
                            raise ValueError('unexpected proposal')
                        stats.setdefault('first_ms', round((time.monotonic()-start)*1000))
                        proposal = stats.setdefault('_calls', {}).setdefault(idx, {'id':'','name':'','arguments':''})
                        function = call.get('function') or {}
                        for k in proposal:
                            value = (call if k=='id' else function).get(k) or ''
                            if not isinstance(value,str) or len(proposal[k])+len(value)>131072:
                                raise ValueError('proposal too large')
                            proposal[k]+=value
                    if choice.get('finish_reason'):
                        stats['finish'] = str(choice['finish_reason'])[:32]
                    piece = delta.get('content')
                    if piece:
                        if not isinstance(piece, str):
                            raise ValueError('content')
                        piece.encode()
                        stats.setdefault('first_ms', round((time.monotonic()-start)*1000))
                        yield piece
    finally:
        job.sock = None
        release(conn)


def prompt_tokens(url, key, payload, job):
    """Measure the deployed template on the same backend. No text generation."""
    u,conn=open_model(url)
    if not u.path.endswith('/v1/chat/completions'):
        raise ValueError('endpoint')
    headers={'Content-Type':'application/json'}
    if key:
        headers['Authorization']='Bearer '+key
    def post(path,data):
        if job.cancelled.is_set():
            raise ValueError('stop')
        if not conn.sock:
            conn.connect()
            # Keep the short connect timeout, allow a busy backend the same
            # response time as the corresponding chat request.
            conn.sock.settimeout(getattr(url,'timeout',180))
        job.sock=conn.sock
        conn.request('POST',u.path.removesuffix('/v1/chat/completions')+path,
                     json.dumps(dict(data,model=payload['model']),ensure_ascii=False).encode(),headers)
        with conn.getresponse() as res:
            if res.status!=200:
                raise ValueError('tokenizer')
            return json.loads(res.read(8*1024*1024))
    try:
        prompt=post('/apply-template',payload)['prompt']
        return len(post('/tokenize',dict(content=prompt,parse_special=True,add_special=True))['tokens'])
    finally:
        job.sock=None
        release(conn)
