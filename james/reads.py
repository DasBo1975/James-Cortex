"""Authenticated MCP reads. Preserve result types, fields, order and values except credentials."""
import hashlib
import http.client
import json
import re
import time
from datetime import datetime
from zoneinfo import ZoneInfo
from .catalog import IO
from .hub import Denied, Failed, Unclear, parse

MASK='[Zugangsdaten geschützt]'
KEY=re.compile(
    r'passwor[td]|passwd|passphrase|kennwort|credential|secret|zugangsdaten|'
    r'(?:api|admin|access|auth|private|ssh|signing|session|bearer|client|service|encryption)[_. -]?(?:key|token|schlüssel|schluessel)|'
    r'(?:^|[\W_\d])(?:pw|pwd|token|pin|pincode|otp|key|schlüssel|schluessel|bearer|cookie|authorization|auth|oauth|sessionid)(?:$|[\W_\d])|'
    r'(?:token|schlüssel|schluessel)$|(?:api|auth|access|client|service|private)[_-]?key',re.I)
SECRET=re.compile(
    r'-----BEGIN (?:[\w ]+ )?PRIVATE KEY|(?:^|\s)(?:bearer|basic)\s+[a-z0-9_\-+/=.]+|'
    r'://[^/\s]+:[^/\s]*@|(?:token|passwor[dt]|pwd|api[ _-]?key|secret|kennwort|authorization|cookie)["\']?\s*[:=]\s*\S|'
    r'\beyJ[\w-]+\.[\w-]+\.[\w-]+|\b(?:sk-|ghp_|mcphub_)[a-zA-Z0-9_-]+',re.I)


def compact(data):
    return json.dumps(data,ensure_ascii=False,separators=(',',':'),allow_nan=False)


def title_view(question,value):
    """Project explicit title requests only, keeping every result and its ID."""
    terms=set(re.findall(r'[^\W_]+',question.casefold()))
    if (not terms.intersection({'titel','seitentitel','dokumenttitel','title','titles'})
            or terms.intersection({'und','and','auch','also','zusammenfassung','inhalt','content','link',
                                   'links','summary','url','datum','date','wann','when','autor','author'})):
        return value
    obj=json.loads(value)
    if not isinstance(obj,dict):
        return value
    rows=obj.get('data')
    if not isinstance(rows,list) or not rows or not all(
            isinstance(row,dict) and 'id' in row and isinstance(row.get('title',row.get('name')),str)
            and ('url' in row or 'slug' in row) for row in rows):
        return value
    return compact({**obj,'data':[dict(id=r['id'],title=r.get('title',r.get('name'))) for r in rows],
                    'projection':'titles and IDs only'})


def credential(field):
    return KEY.search(re.sub(r'([a-z])([A-Z])',r'\1 \2',field)) or SECRET.search(field)


def protect(data):
    if isinstance(data,list):
        return [protect(item) for item in data]
    if isinstance(data,dict):
        marked=any(data.get(k) is True for k in ('protected','sensitive','secret','encrypted'))
        marked=marked or any(credential(str(data.get(k,''))) for k in ('id','stateId','name','role','_id'))
        return {MASK if SECRET.search(k) else k:
                MASK if credential(k) or (marked and k not in ('id','stateId','role','_id','type'))
                else protect(v) for k,v in data.items()}
    if isinstance(data,str) and SECRET.search(data):
        return MASK
    return data


def state_times(data,received_ms):
    """Keep ioBroker ts and lc intact. Age refers to this read, even in history."""
    rows=data.get('states') if isinstance(data,dict) else None
    if not isinstance(rows,list):
        return data
    from .settings import local_zone
    berlin=ZoneInfo(local_zone.get())
    def local(ms):
        seconds,millis=divmod(ms,1000)
        return datetime.fromtimestamp(seconds,berlin).replace(
            microsecond=millis*1000).isoformat(timespec='milliseconds')
    result=[]
    for row in rows:
        ts=row.get('ts') if isinstance(row,dict) else None
        if type(ts) is not int or 'core_zeit' in row:
            result.append(row)
            continue
        try:
            updated=local(ts)
        except (OverflowError,OSError,ValueError):
            result.append(row)
            continue
        delta=received_ms-ts
        hours,rest=divmod(abs(delta),3600000)
        minutes,ms=divmod(rest,60000)
        age=f'{hours} h {minutes} min {ms/1000:g} s'
        if delta<0:
            age+=' nach Abruf (Zeitabweichung)'
        result.append(dict(row,core_zeit=dict(aktualisiert_ts=updated,
            abgerufen=local(received_ms),alter_beim_abruf=age)))
    return dict(data,states=result)


def run(hub,wires,call,job,receipt,pages):
    """No prose or historical messages reach this path. One live RPC per structured read."""
    name=call['name']
    wire=wires.get(name)
    source='ioBroker' if wire and wire.startswith(IO) else (wire or 'Core').rsplit('-',1)[0]
    start=time.monotonic()
    def log(state,**details):
        receipt(dict(source=source,kind=name if wire else 'invalid',target=wire or '',state=state,
                     ms=round((time.monotonic()-start)*1000),**details))
    args={}
    try:
        if not wire:
            raise Denied('unknown')
        raw=parse(call['arguments'])
        if not isinstance(raw,dict) or protect(raw)!=raw:
            raise Denied('arguments')
        if (wire==IO+'get_states' or name=='get_states' or wire.endswith('-get_states')) and any(credential(path) for path in raw.get('ids',[]) if isinstance(path,str)):
            raise Denied('credentials')
        args=raw.copy()
        offset=raw.pop('core_offset',0)
        signature=(wire,json.dumps(raw,sort_keys=True))
        # Zero is the start of a fresh read. Only issued positive cursors are local.
        if type(offset)!=int or offset<0:
            raise Denied('cursor')
        if offset:
            if (signature,offset) not in pages:
                raise Denied('cursor')
            log('catalogued',tool=wire)
            return args,pages.pop((signature,offset)),signature,offset
        log('requested',tool=wire)
        if job.cancelled.is_set():
            raise Unclear()
        hub.deadline=time.monotonic()+22
        data=hub.call(wire,raw)
        received_ms=time.time_ns()//1000000
        clean=protect(data)
        value=compact(clean)
        log('executed',tool=wire,sha256=hashlib.sha256(value.encode()).hexdigest())
        if (wire==IO+'get_states' or name=='get_states' or wire.endswith('-get_states')):
            value=compact(state_times(clean,received_ms))
        log('confirmed',tool=wire,redacted=clean!=data)
        return args,value,signature,0
    except Denied as exc:
        state,reason='denied',str(exc) or 'schema'
    except (Failed,TimeoutError,ConnectionError) as exc:
        state,reason='failed',type(exc).__name__
    except (OSError,ValueError,TypeError,AttributeError,KeyError,IndexError,RecursionError,
            OverflowError,http.client.HTTPException,Unclear) as exc:
        state,reason='uncertain',type(exc).__name__
    log(state,reason=reason)
    return args,compact(dict(error=state,reason=reason)),None,0
