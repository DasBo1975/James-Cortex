"""Operator-owned selection. No model or browser receives a signing capability."""
from .site import VALUES
import http.client
import json
import re
import subprocess
import time
from .i18n import strings
import uuid

from . import context, reads
from .hub import Denied, Failed, Unclear
from .inference import Job

PREFIX='james-inventory-device_'
ERRORS=(Denied,Failed,Unclear,OSError,ValueError,TypeError,KeyError,AttributeError,
        http.client.HTTPException,subprocess.SubprocessError)


def invoke(hub, operation, **args):
    from .direct import Direct
    if isinstance(hub,Direct):
        return hub.dispatch(operation,**args)
    name=PREFIX+operation
    if name not in hub.descriptions:
        raise Denied()
    raw=json.dumps(dict(turn=hub.job.id,issued=int(time.time()),**args),
                   separators=(',',':'),ensure_ascii=False)
    signed=('james-selection/v1|device_'+operation+'|'+raw).encode()
    sig=subprocess.run(['/usr/bin/openssl','dgst','-sha256','-sign',str(hub.sign_key)],
                       input=signed,capture_output=True,timeout=2,check=True)
    if hub.job.cancelled.is_set():
        raise Unclear()
    response=hub.rpc('tools/call',dict(name=name,arguments=dict(body=dict(
        payload=raw,signature=sig.stdout.hex()))))
    items=response.get('content')
    if (response.get('isError',False) is not False or not isinstance(items,list)
            or len(items)!=1 or items[0].get('type')!='text'):
        raise Unclear()
    data=json.loads(items[0]['text'])
    if operation=='switch':
        if data.get('turn')!=hub.job.id or data.get('submitted') is not True:
            raise Unclear()
    elif type(data.get('revision'))!=int or not isinstance(data.get('points'),list):
        raise Unclear()
    return data


def manage(core, req):
    action=req['action']
    if action not in ('list','sync','device','room','measure'):
        raise ValueError()
    hub=core.hub(Job(uuid.uuid4().hex))
    hub.catalog()
    if action=='measure':
        state=invoke(hub,'catalog')
        if state['revision']!=req['revision']:
            raise Unclear()
        selected=[p for p in state['points'] if p['key']==req['key'] and p['read']]
        if len(selected)!=1:
            raise Denied()
        p=selected[0]
        wire='iobroker-local-ki-get_states'
        stats=dict(actions=[],tool_ms=0)
        text=answer(p,hub,{'get_states':wire},hub.job,stats)
        if 'evidence' in stats:
            row=stats['evidence'][0]['Daten']['Abruf'][0]
            if context.quality(row) and type(row.get('wert')) is bool:
                text=('Wahr (true)' if row['wert'] else 'Falsch (false)')+' · '+context.timestamp(row['Zeit']['aktualisiert_ts'])
        return dict(text=text)
    if action=='list':
        return invoke(hub,'catalog',details=True)
    params=dict(action=action,revision=req['revision'],details=True)
    if action in ('device','room'):
        params['edit']=req['edit']
    result=invoke(hub,'manage',**params)
    # Verify the committed revision independently before confirming in the UI.
    if invoke(hub,'catalog',details=True)!=result:
        raise Unclear()
    if action=='room' and req['edit'].get('from'):
        core.store.move_satellites(req['edit']['from'],req['edit']['to'])
    return result


def normalized(s):
    return ' '.join(context.norm(s).replace('-',' ').split())


def targets(point,normalize=normalized):
    room=normalize(point['room'])
    for item in [point['name'],*point['aliases']]:
        name=normalize(item)
        if not name:
            continue
        yield name
        if room:
            yield room+' '+name
            yield room+name
            yield name+' im '+room
            yield name+' in der '+room
            yield 'im '+room+' '+name
            yield 'in der '+room+' '+name


def addressed(question,name):
    """Only remove an explicit salutation. Never reinterpret an unmarked target."""
    if not name or not name.strip():
        return question
    pattern=re.escape(name.strip())
    return re.sub(r'^(?:(?:hey|hallo)\s+'+pattern+r'[,!]?\s+|'+pattern+r'[,!]\s+)',
                  '',question,count=1,flags=re.I)


def order(question):
    s=re.sub(r'^(?:hey )?james[,!]?\s+', '', normalized(question))
    match=re.fullmatch(r'(?:bitte )?(?:schalte?|mache?) (?:bitte )?(.+?) (?:bitte )?(an|ein|aus)(?: bitte)?[.!]?',s)
    if not match:
        match=re.fullmatch(r'(?:(?:kannst|koenntest|wuerdest) du (?:bitte )?|bitte )(.+?) (?:bitte )?(an|ein|aus)(?:schalten|machen)(?: bitte)?[.!?]?',s)
    if match:
        return match[1],match[2]!='aus'


def dim_order(question):
    # Parse a whole absolute request. Keep signs intact until the numeric check.
    s=' '.join(context.norm(question).split())
    s=re.sub(r'^(?:hey )?james[,!]?\s+', '', s)
    polite=re.fullmatch(r'(?:kannst|koenntest|wuerdest) du (?:bitte )?(.+?) (?:bitte )?auf (\d{1,3})\s*(?:%|prozent) (?:dimmen|stellen|setzen)(?: bitte)?[?!.]?',s)
    match=polite or re.fullmatch(r'(?:bitte )?(?:(?:dimme?|stelle?|setze?) (?:bitte )?)?(.+?) (?:bitte )?(?:auf )?(\d{1,3})\s*(?:%|prozent)(?: bitte)?[.!]?',s)
    if not match or re.search(r'(?:^|\s)[+-](?:\s|$)|[-+]$|[?!,;]|(?:^|\s)(?:nicht|kein|ohne|oder|und|wenn|ob|ist|war|sind|wieso|wie|um)(?:\s|$)',match[1]):
        return None
    target=re.sub(r'\b(?:die|das|der|den|dem|des|bitte)\s+', '', normalized(match[1]))
    return target,int(match[2])


def dim_plan(order,points):
    text,percent=order
    named=[p for p in points if p.get('device') and target_match(text,p)]
    if len({p['device'] for p in named})>1:
        return 'Welches Gerät oder welche Eigenschaft meinst du genau?'
    hits=[]
    for p in points:
        if not p.get('device') or p.get('role') not in ('level.dimmer','level.brightness'):
            continue
        room=normalized(p['room'])
        if p in named or (room and text in (room,'im '+room,'in '+room)):
            hits.append(p)
    if not hits:
        return None
    if named and hits[0]['device']!=named[0]['device']:
        return 'Welches Gerät oder welche Eigenschaft meinst du genau?'
    if len(hits)!=1:
        return 'Mehrere Helligkeitswerte passen. Nenne bitte den eindeutigen Gerätenamen.'
    if percent==0:
        return '0 Prozent kann das Licht ausschalten. Nutze dafür den separaten Ausschaltbefehl.'
    if not 1<=percent<=100:
        return 'Bitte gib eine Helligkeit zwischen 1 und 100 Prozent an.'
    p=hits[0]
    if not (p.get('dim') and p.get('dimmer') and p['read']):
        return 'Für dieses Gerät ist das Dimmen nicht freigegeben.'
    return p,percent


def reading_kind(p):
    """Classify a reading by its source, never by its current numeric value."""
    prop=normalized(p['function'])
    role=p.get('role','').split('.')
    if p.get('writable') or ('switch' in role and p.get('type')=='boolean'):
        # Generic binary aliases may express a property rather than a switch.
        if (role==['switch'] and not p.get('write') and
                prop not in ('switch','schalter','schaltzustand','state','zustand','versorgung')):
            return 'property'
        return 'switch'
    if 'dimmer' in role or 'brightness' in role:
        return 'brightness'
    if context.operating(p):
        return 'state'
    kind=context.property_of(p)
    if kind in ('power','energy','temperature','humidity','brightness'):
        return kind
    if prop in ('zustand','status','state','betriebszustand','betriebsstatus','betrieb') and not p.get('unit'):
        return 'state'
    return 'property'


PRESENCE=('zuhause','zu hause','anwesend')


def reading_rank(p,attr):
    kind=reading_kind(p)
    prop=normalized(p['function'])
    if p.get('type')=='boolean' and prop in PRESENCE and attr.removeprefix('noch ') in PRESENCE:
        return 3
    # "noch" modifies the current state, not the name. Never drop a negation.
    if attr in ('noch an','noch aus','noch ein','noch eingeschaltet','noch ausgeschaltet','noch in betrieb'):
        attr=attr.removeprefix('noch ')
    if attr in ('','zustand','status','state','an','aus','ein','eingeschaltet','ausgeschaltet'):
        if kind=='state':
            return 3
        if kind=='switch':
            return 2
        if not attr and kind=='property' and p.get('type')=='boolean':
            return 1
        return 0
    if attr in ('betriebszustand','betriebsstatus','betrieb','laeuft','in betrieb'):
        return 3 if kind=='state' else 0
    if attr in ('schalter','schaltzustand','switch'):
        return 3 if kind=='switch' else 0
    if attr==prop:
        return 3
    if kind not in ('property','switch','state') and attr in context.PROPERTIES[kind].split():
        return 2
    return 0


def display_name(p,case='nom'):
    name=p['name'].strip()
    article=p.get('article','')
    # Also handle names entered with an article before the optional field existed.
    prefix=re.match(r'^(der|die|das)\s+(.+)$',name,re.I)
    if prefix:
        article=article or prefix[1].lower()
        name=prefix[2]
    if article not in ('der','die','das'):
        return name if p.get('type')=='boolean' and reading_kind(p)=='property' else f'„{name}“'
    if case=='acc' and article=='der':
        article='den'
    if case=='dat':
        article='der' if article=='die' else 'dem'
    return (article.capitalize() if case=='nom' else article)+' '+name


def spoken_article(plan,question):
    """An explicit article for the full name is valid only for this one reply."""
    if not isinstance(plan,tuple):
        return plan
    p,value=plan
    if p.get('article') or re.match(r'^(der|die|das)\s+',p['name'],re.I):
        return plan
    text=separated(question)
    match=re.search(r'\b(ist|laeuft|meldet|zeigt|hat|schalt|schalte|mach|mache|dimme|stell|stelle|setze|du) (?:bitte )?(der|die|das|den) (.+)',text)
    if not match:
        return plan
    verb,article,tail=match.groups()
    if article in ('der','den') and (article=='der')!=(verb in ('ist','laeuft','meldet','zeigt')):
        return plan
    name=read_name(separated(p['name']))
    # Never carry an alias's gender over to a different device name.
    for m in re.finditer(r'[ .!?,]|$',tail):
        if m.start()>2*len(name):
            break
        if read_name(tail[:m.start()])==name:
            return dict(p,article='der' if article=='den' else article),value
    return plan


def describe(p,row):
    kind=reading_kind(p)
    value=row['wert']
    name=display_name(p)
    prop=p['function'].strip()
    if type(value) is bool:
        if kind=='switch':
            state='eingeschaltet' if value else 'ausgeschaltet'
            if 'light' in p['role'].split('.'):
                return context.wording(f'{name} ist {state}.',f'{name} ist laut letzter Meldung {state}.')
            return context.wording(f'Der Schalter von {display_name(p,"dat")} ist {state}.',
                                   f'Bei {display_name(p,"dat")} ist der Schalter {state}.')
        if normalized(prop) in PRESENCE:
            return f'{name} war zuletzt '+('zu Hause.' if value else 'nicht zu Hause.')
        if kind=='state':
            return f'{name} meldet für „{prop}“ '+('ja.' if value else 'nein.')
        return f'Bei {display_name(p,"dat")} ist „{prop}“ '+('aktiv.' if value else 'inaktiv.')
    if type(value) in (float,int):
        unit=row.get('unit') or p.get('unit','')
        if kind=='brightness' and not unit and p.get('min')==0 and p.get('max')==100:
            unit='%'
        number=(str(value).replace('.',',')+' '+unit).strip()
        label={'power':'Leistung','energy':'Energie','temperature':'Temperatur',
               'humidity':'Luftfeuchtigkeit','brightness':'Helligkeit'}.get(kind)
        if label:
            return context.measurement(display_name(p,'dat'),label,number)
        return f'{name} meldet für „{prop}“ den Wert {number}.'
    if kind=='state':
        return context.state_sentence(name,value)
    return f'{name} meldet für „{prop}“ den Wert „{value}“.'


def locate(question, points, *, clarify=False):
    dim=dim_order(question)
    if dim:
        return dim_plan(dim,points)
    command=order(question)
    def strip_articles(text):
        return re.sub(r'\b(?:die|das|der|den|dem|des|bitte)\s+', '', text)
    if command:
        text=strip_articles(command[0])
        named=[p for p in points if p.get("device",True) and target_match(text,p)]
        hits=[p for p in named if p['writable']]
        if len({p.get('device') or p.get('key') or p.get('id') for p in named})>1:
            return 'Welches Gerät oder welche Eigenschaft meinst du genau?'
        if not hits and named:
            return 'Für dieses Ziel ist keine Schaltfunktion eingerichtet.'
        if len(hits)>1:
            return 'Mehrere Schalter passen. Bitte nenne den eindeutigen Rufnamen und den Raum.'
        if hits:
            if not (hits[0]['write'] and hits[0]['read']):
                return 'Für diesen Datenpunkt ist das Schalten nicht freigegeben.'
            return hits[0],command[1]
        return
    if reads.credential(question):
        return
    # Only match read targets. Never rewrite the transcript, signs or commands.
    raw=re.sub(r'^(?:hey )?james[,!]?\s+', '', question.strip(), flags=re.I).rstrip('.?!')
    matches=list(read_matches(strip_articles(separated(raw)),points))
    if matches:
        best=max(rank for rank,_ in matches)
        chosen=[p for rank,p in matches if rank==best]
        if len(chosen)==1 and len({p.get('device') or p.get('key') for _,p in matches})==1:
            return chosen[0],None
        if clarify:
            return 'Welches Gerät oder welche Eigenschaft meinst du genau?'


WORD_JOIN=re.compile(r'(?<=[^\W\d_])[-‐‑](?=[^\W\d_])')


def separated(text):
    return normalized(WORD_JOIN.sub(' ',text))


def read_name(text):
    # Compare complete names only. Keep boundaries around numbers, e.g. 1 2 vs 12.
    return re.sub(r'(?<=[^\W\d_]) (?=[^\W\d_])','',text)


def name_keys(text):
    """Fold letter boundaries. Allow one dropped double letter at a split only."""
    yield read_name(text)
    for gap in re.finditer(r'([^\W\d_]) (?=[^\W\d_])',text):
        yield read_name(text[:gap.end()-1]+gap[1]+text[gap.end():])


def target_match(text,point):
    names={read_name(k) for k in targets(point,separated)}
    text=separated(text)
    return len(text)<=2*max(map(len,names),default=0) and any(k in names for k in name_keys(text))


def read_parts(text,wanted,longest):
    # Split off a property at a real word boundary before folding a compound name.
    if len(text)<=longest:
        yield text,wanted
    if wanted:
        return
    for gap in re.finditer(' ',text):
        if gap.start()<=longest:
            yield text[:gap.start()],text[gap.end():]
        if len(text)-gap.end()<=longest:
            prop=text[:gap.start()].removesuffix(' von').removesuffix(' vom')
            yield text[gap.end():],prop


def read_matches(text,points):
    text=' '.join(re.sub(r'\b(?:gerade|aktuell|momentan|jetzt)\b','',text).split())
    prefix=re.match(r'^(wie hoch ist|wie warm ist|wie hell ist|wie ist|was meldet|was zeigt|ist|laeuft|zeige mir|zeig mir|zeige|zeig|welchen status hat|welchen zustand hat|welchen betriebszustand hat|welchen schaltzustand hat|wie viel watt zieht|welche leistung hat)\s+',text)
    wanted=''
    if prefix:
        text=text[prefix.end():]
        wanted={'wie warm ist':'temperatur','wie hell ist':'helligkeit','laeuft':'betrieb',
                'welchen betriebszustand hat':'betriebszustand','welchen schaltzustand hat':'schaltzustand',
                'welchen status hat':'status','welchen zustand hat':'zustand',
                'wie viel watt zieht':'leistung','welche leistung hat':'leistung'}.get(prefix[1],'')
    index={}
    for p in points:
        if not p['read'] or ('device' in p and not p['device']):
            continue
        for name in set(map(read_name,targets(p,separated))):
            index.setdefault(name,[]).append(p)
    scores={}
    # A name with N letters can contain at most N-1 optional separators.
    for name,attr in read_parts(text,wanted,2*max(map(len,index),default=0)):
        for p in (p for key in name_keys(name) for p in index.get(key,())):
            rank=reading_rank(p,attr)
            if rank and (id(p) not in scores or rank>scores[id(p)][0]):
                scores[id(p)]=(rank,p)
    yield from scores.values()


def voice_plan(question,table,satellite,stats):
    """Scope only this turn. Never retry a local operation in a different room."""
    points=[p for p in table['points'] if p.get('device')]
    rooms=table['rooms']
    room=satellite['room'] if satellite['room'] in rooms else ''
    raw=re.sub(r'^(?:hey )?james[,!]?\s+', '', question.strip(), flags=re.I)
    words=' '.join(context.words(normalized(raw)))
    named={r for r in rooms if ' '+normalized(r)+' ' in ' '+words+' '}
    for p in points:
        r=normalized(p['room'])
        if r and any(r+normalized(k) in words.split() for k in [p['name'],*p['aliases']] if k):
            named.add(p['room'])
    stats['satellite']=dict(name=satellite['name'],room=room,explicit=sorted(named))
    target=next(iter(named)) if len(named)==1 else room
    # Whisper may separate a fronted room from its target with a comma.
    # Only join an exact, unambiguous room prefix. Keep questions, negation
    # and additional clauses intact. Never change the stored transcript.
    prefix, comma, rest = raw.partition(',')
    if (comma and ',' not in rest and len(named)==1 and
            normalized(prefix)==normalized(target) and rest.strip()):
        raw=prefix.strip()+' '+rest.strip()
    # Short imperatives may only match a complete operator-defined target.
    text=normalized(raw).rstrip('!.')
    short=re.fullmatch(r'(.+?) (an|ein|aus)(?: bitte)?',text)
    if short and any(target_match(short[1],p) for p in points):
        raw='Schalte '+text
    if re.fullmatch(r'\d{1,3}\s*(?:%|prozent)',text):
        if not room:
            return 'In welchem Raum soll ich dimmen?'
        raw=room+' '+text
    action=order(raw) or dim_order(raw)
    if action and 'voice' in stats:
        # Keep the actual parse even if the device could not be resolved.
        stats['voice'].update(intent='switch' if type(action[1]) is bool else 'dim',value=action[1])
    if len(named)>1:
        if action:
            return 'Welchen Raum meinst du genau?'
        return None
    local=[p for p in points if p['room']==target]
    if action and not target:
        return 'Für welchen Raum ist der Auftrag gedacht?'
    plan=locate(raw,local,clarify=True) if target else None
    if plan is not None:
        return plan
    if action:
        return 'Welches Gerät in welchem Raum meinst du genau?'
    if not named:
        # Only a read may fall back to a unique named target beyond the satellite room.
        return locate(raw,points,clarify=True)


def status_plan(clauses,table,satellite,stats):
    """Resolve each subject independently, using only the read side of the catalogue."""
    room=satellite['room'] if satellite else ''
    chosen={}
    explicit=set()
    for subject,attr in clauses:
        text=separated(subject)
        named={r for r in table.get('rooms',[]) if ' '+normalized(r)+' ' in ' '+text+' '}
        explicit.update(named)
        target=re.sub(r'\b(?:die|das|der|den|dem|des|bitte)\s+', '',text)
        matches=list(read_matches(target+' '+attr,table['points']))
        if room and not named:
            local=[m for m in matches if m[1]['room']==room]
            matches=local or matches
        if not matches:
            return None
        rank=max(r for r,_ in matches)
        best={p['id']:p for r,p in matches if r==rank}
        if len(best)!=1 or len({p.get('device') or p.get('key') or p['id'] for _,p in matches})!=1:
            return 'Welches Gerät oder welche Eigenschaft meinst du genau?'
        point=next(iter(best.values()))
        p,_=spoken_article((point,None),'ist '+subject+' '+attr)
        chosen.setdefault(p['id'],p)
    if satellite:
        stats['satellite']=dict(name=satellite['name'],room=room,explicit=sorted(explicit))
    return list(chosen.values())


def prepare(question, hub, stats, satellite=None, *, clauses=None):
    if not hub or PREFIX+'catalog' not in getattr(hub,'descriptions',{}):
        return
    start=time.monotonic()
    try:
        table=invoke(hub,'catalog')
        stats['device_revision']=table['revision']
        if clauses is None:
            clauses=context.state_clauses(question)
        if clauses:
            if reads.credential(question):
                return None
            return status_plan(clauses,table,satellite,stats)
        if satellite:
            return spoken_article(voice_plan(question,table,satellite,stats),question)
        plan=spoken_article(locate(question,table['points'],clarify=True),question)
        if order(question) and plan is None:
            return 'Ich konnte keinen eindeutig freigegebenen Schalter zuordnen und habe nichts geschaltet.'
        return plan
    except ERRORS as exc:
        stats['device_error']=type(exc).__name__
        if order(question) or dim_order(question):
            return 'Ich konnte die Freigabe nicht prüfen und habe nichts geschaltet.'
    finally:
        stats['device_ms']=round((time.monotonic()-start)*1000)
        stats['tool_ms']+=stats['device_ms']


def answer(p,hub,wires,job,stats,language='de'):
    def lookup(name,args):
        def record(event):
            event.update(origin='context',round=0,call_id='selection',at_ms=time.time_ns()//1000000)
            stats['actions'].append(event)
            stats['action']=event['state']
        _,raw,_,_=reads.run(hub,wires,dict(name=name,arguments=reads.compact(args)),job,record,{})
        return json.loads(raw)
    if 'get_states' not in wires:
        return 'Der Lesezugang ist nicht verfügbar.'
    start=time.monotonic()
    try:
        points=p if isinstance(p,list) else [p]
        rows=context.observe(points,lookup)
        stats['evidence']=[dict(Quelle=getattr(getattr(hub,'api',None),'category',VALUES.get('category','Geräteauswahl')),Werkzeuge=['get_states'],Daten=dict(Abruf=rows))]
        by_id={row['id']:row for row in rows}
        confirmed=[]
        lines=[]
        for point in points:
            row=by_id.get(point['id'],{})
            if point.get('report'):
                from .i18n import strings
                labels=strings(language)['ui']
                if (row.get('reported_only') is not True or row.get('reported_by')!=point['report']['source']
                        or type(row.get('wert')) is not bool or not row.get('Zeit')):
                    lines.append(labels['reportUnavailable'].format(name=point['name']))
                    continue
                stamp=row['Zeit']['aktualisiert_ts']
                if language=='en':
                    from .settings import local_zone
                    from datetime import datetime
                    from zoneinfo import ZoneInfo
                    when=datetime.fromisoformat(stamp).astimezone(ZoneInfo(local_zone.get())).strftime('%Y-%m-%d %H:%M')
                else:
                    when=context.timestamp(stamp)
                present=normalized(point['function']) in PRESENCE or normalized(point['function']) in ('home','at home','present')
                label=('reportHome' if row['wert'] else 'reportAway') if present else ('reportYes' if row['wert'] else 'reportNo')
                lines.append(labels[label].format(name=point['name'],prop=point['function'],when=when))
            elif context.quality(row) and type(row.get('wert')) in (int,float,str,bool):
                confirmed.append(point)
                lines.append(describe(point,row))
            else:
                lines.append('Für „'+point['name']+'“ fehlt mir ein bestätigter Wert.')
        if confirmed:
            stats['references']=dict(household=dict(selected=[item['id'] for item in confirmed],items=[
                dict(id=item['id'],name=item['name'],role=item['role'],unit=item.get('unit')) for item in confirmed]))
        if lines:
            return ' '.join(lines)
    except ERRORS:
        pass
    finally:
        stats['tool_ms']+=round((time.monotonic()-start)*1000)
    return 'Ich konnte den aktuellen Wert nicht sicher bestätigen.'


def physical(hub,target,maximum=None):
    rows=hub.call('iobroker-local-ki-get_states',dict(ids=[target])).get('states')
    if not isinstance(rows,list) or len(rows)!=1:
        raise Unclear()
    r=rows[0]
    val=r.get('value')
    valid=(type(val) is bool if maximum is None else
           type(val) in (int,float) and 0<=val<=maximum)
    if (r.get('id')!=target or r.get('error') or r.get('q') not in (0,None)
            or not valid or type(r.get('ts'))!=int
            or not 0<r['ts']<=time.time_ns()//1000000):
        raise Unclear()
    return dict(value=r['value'],ts=r['ts'],ack=r.get('ack') is True)


def switch(p,value,hub,job,stats):
    started=time.monotonic()
    dim=type(value) is int
    profile=p.get('dimmer') or {}
    target=profile.get('target') if dim else p['target']
    maximum=profile.get('max') if dim else None
    event=dict(source='MCPHub',kind='dim' if dim else 'switch',origin='Core A',target=target,
               tool=PREFIX+'switch',at_ms=time.time_ns()//1000000,requested=value,
               attempted=False,state='uncertain')
    if hasattr(hub,'dispatch'):
        event.update(source='ioBroker',tool=getattr(getattr(hub,'api',None),'transport','Simple-API'))
    stats['actions'].append(event)
    label=display_name(p)
    obj=display_name(p,'acc')
    state='eingeschaltet' if value else 'ausgeschaltet'
    try:
        extra={}
        expected=value
        if dim:
            if not (p.get('dim') and p['read'] and target and type(maximum) is int
                    and maximum>=100 and 1<=value<=100):
                raise Denied()
            extra['mode']='dim'
            expected=(maximum*value+50)//100
            event['raw_expected']=expected
        elif not (p['write'] and p['read'] and p['writable'] and type(value) is bool):
            raise Denied()
        before=event['before']=physical(hub,target,maximum)
        if not before['ack'] or job.cancelled.is_set():
            raise Unclear()
        if before['value']==expected:
            event.update(state='confirmed',reason='already')
            if dim:
                return f'{label} ist bereits auf {value} Prozent eingestellt.'
            return f'{label} ist bereits {state}.'
        event.update(attempted=True,sent_ms=time.time_ns()//1000000)
        stats['external_changes']=None
        floor=invoke(hub,'switch',revision=stats['device_revision'],key=p['key'],value=value,**extra)
        if event['source']=='ioBroker' and type(floor) is int and floor>0:
            event['source_floor_ms']=floor
        event['submitted']=True
        until=min(hub.deadline,time.monotonic()+5)
        while not job.cancelled.is_set() and time.monotonic()<until:
            after=event['after']=physical(hub,target,maximum)
            if (after['ack'] and after['value']==expected and after['ts']>before['ts']
                    and after['ts']>=event.get('source_floor_ms',event['sent_ms'])):
                event['state']='confirmed'
                stats['external_changes']=1
                if dim:
                    verb='gedimmt' if expected<before['value'] else 'eingestellt'
                    return context.wording(f'Ich habe {obj} auf {value} Prozent {verb}.',
                                           f'{label} ist jetzt auf {value} Prozent eingestellt.')
                return context.wording(f'Erledigt, {display_name(p,"mid")} ist {state}.',
                                       f'Ich habe {obj} {state}.',f'{label} ist jetzt {state}.')
            time.sleep(.25)
    except ERRORS as exc:
        event['reason']=type(exc).__name__
        from .direct import WriteDenied
        if isinstance(exc,WriteDenied):
            event['state']='denied'
            stats['external_changes']=0
            return strings()['broker']['writeDenied']
    finally:
        event['ms']=round((time.monotonic()-started)*1000)
        stats['tool_ms']+=event['ms']
        stats['action']=event['state']
    if dim:
        return 'Ich konnte die Helligkeit nicht bestätigen. Ich versuche es nicht erneut.'
    return 'Die Schaltung ist nicht bestätigt. Ich versuche sie nicht erneut.'
