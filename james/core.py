"""Conversation orchestration. One active inference slot per service."""
import http.client
import json
from contextlib import closing
from itertools import chain
import re
import threading
import time
from pathlib import Path
from .inference import Job, stream, prompt_tokens
from .profile import Profile
from . import reads, catalog, context, devices, proof, learning
from .hub import Denied, Unclear, Failed, office_request, operate, OFFICE
from .settings import Settings, local_zone
from .i18n import strings


class Busy(Exception):
    pass


class Core:
    def __init__(self, store, cfg, key, hub=None, *, profile=None):
        self.store, self.cfg, self.key = store, cfg, key
        self.registry=None
        self._models = {m['id']: m for m in cfg.get('models',[])}
        self.settings = Settings(store, cfg)
        self.sources=None
        self.direct = None
        self.profile = profile or Profile(Path(store.path).parent/'personality')
        self.hub = hub
        self.memory = None
        self.lock = threading.Lock()
        self.job = None

    @property
    def models(self):
        return self.registry.profiles if self.registry else self._models

    def stop(self, ident):
        with self.lock:
            if not self.job or ident != self.job.id:
                return False
            self.job.stop()
            return True

    def ask(self, data, emit, *, satellite=None, account=False):
        token = local_zone.set(self.settings.general['zone'])
        identity = learning.assistant.set(self.settings.general['name'])
        try:
            return self._ask(data,emit,satellite=satellite,account=account)
        finally:
            learning.assistant.reset(identity)
            local_zone.reset(token)

    def _ask(self, data, emit, *, satellite=None, account=False):
        chosen = data.get('model','')
        model = self.models[chosen] if chosen else None
        question, ident, chat = data['question'].strip(), data['turn'], data['chat']
        limit = data.get('limit')
        if (not question or not re.fullmatch('[a-f0-9]{32}', ident)
                or (chat is not None and not re.fullmatch('[a-f0-9]{32}', chat))
                or not isinstance(chosen,str)
                or (model and (type(limit) is not int or not 16 <= limit <= model['max_output']))):
            raise ValueError('input')
        job = Job(ident)
        job.question=question
        job.source=satellite['mac'] if satellite else None
        job.notified=False
        job.started=time.monotonic()
        job.stage='preparing'
        with self.lock:
            if self.job:
                raise Busy()
            self.job = job
        try:
            start=time.monotonic()
            stats=dict(context_version=2,omitted=0,pairs=0,model=chosen,actions=[],action='none',
                       rounds=0,model_rounds=[],tool_ms=0,external_changes=0,exchange=[])
            if satellite:
                stats['voice']=dict(source=satellite['mac'],name=satellite['name'],
                                    room=satellite['room'],stt=satellite.get('stt'),recognizer=satellite.get('recognizer'),received=time.time_ns()//1000000)
            command=learning.intent(self.store,chat,question)
            remote=None
            hub,wires=None,{}
            if self.direct and not command:
                hub=self.direct(job)
                wires={'get_states':catalog.IO+'get_states'}
                if model and getattr(hub.api,'context_enabled',False):
                    wires[context.INVENTORY]=context.INVENTORY
            elif self.hub and not command:
                try:
                    hub=self.hub(job)
                    wires=catalog.discover(hub)
                    stats['catalog']=dict(names=len(hub.schemas),tools=list(wires),
                                          ms=round((time.monotonic()-start)*1000))
                except (Denied,Failed,Unclear,OSError,ValueError,TypeError,AttributeError,KeyError,http.client.HTTPException) as exc:
                    stats['actions'].append(dict(source='MCPHub',kind='catalog',target='',at_ms=time.time_ns()//1000000,
                        ms=round((time.monotonic()-start)*1000),state='denied' if isinstance(exc,Denied) else 'failed',
                        reason=type(exc).__name__))
                stats['catalog_steps']=getattr(hub,'timings',[])
            plan=None
            device_text=devices.addressed(question,self.settings.general['name'])
            status_query=[] if command else context.state_clauses(device_text)
            if status_query:
                stats['intent']='status'
            if not command:
                plan=devices.prepare(device_text,hub,stats,satellite,clauses=status_query)
            if satellite and isinstance(plan,tuple):
                point,requested=plan
                stats['voice'].update(device=point.get('name'),location=point.get('room'),value=requested,
                    intent='read' if requested is None else 'switch' if type(requested) is bool else 'dim')
            if satellite and isinstance(plan,list):
                stats['voice'].update(intent='read',device=', '.join(p['name'] for p in plan),
                                      location=', '.join(dict.fromkeys(p['room'] for p in plan)))
            desired=office_request(question) if OFFICE and self.hub and not self.direct and not command and not status_query and plan is None and not satellite else None
            if not command and not status_query and plan is None and desired is None and proof.unresolved(question):
                plan=proof.CLARIFY
                stats['guard_reason']='unresolved_switch'
                if satellite:
                    stats['voice'].update(intent='unclear')
            # The turn guard protects ordering and cancellation. Only B/C use inference.
            with closing(self.store.frames(chat,wires)) as frames:
                latest=next(frames,None)
                previous,exchange=context.resume(latest,wires)
                if self.direct and (context.INVENTORY not in wires or not hub.observed or
                        previous.get('household',{}).get('revision')!=hub.revision or
                        not set(previous.get('household',{}).get('selected',[]))<=
                        {p['id'] for p in hub.observed.values()}):
                    previous,exchange={},[]
                if command:
                    route,reason,direct='C','Gedächtnisverwaltung ohne Modell',True
                elif plan is not None:
                    route,reason,direct='A','Geräteverwaltung',True
                elif desired is not None:
                    route,reason,direct='A','Eindeutiger Schaltauftrag',True
                else:
                    evidence=context.collect(question,exchange,hub,wires,job,stats,previous)
                    if not evidence and self.sources and self.sources.current and not stats.get('device_error'):
                        remote=self.sources.open(job,stats)
                        if remote and len(remote.context)==2:
                            prior={}
                            if latest and latest[2].get('source_revision')==remote.cfg['revision']:
                                prior=context.resume((*latest[:3],[],True),remote.context)[0]
                            stats['source_revision']=remote.cfg['revision']
                            evidence=context.collect(question,[],remote,remote.context,job,stats,prior)
                    if (self.direct or remote) and evidence:
                        stats['local_inventory']=True
                        if any(b['Daten'].get('Abruf') for b in evidence):
                            stats['intent']='status'
                    route,reason,direct=context.decide(question,evidence,stats)
                # Device evidence takes precedence. Personal lookup also works offline.
                if (not direct and not evidence and self.memory and learning.personal_question(question)
                        and not stats.get('device_error') and learning.private_chat(self.store,chat,account,satellite)):
                    try:
                        lookup_start=time.monotonic()
                        local_rules=learning.policy(getattr(self.memory,'personal_store',self.store))['rules']
                        local_hits=self.memory.call('manage','POST','/search',dict(query=question,rules=local_rules))['items']
                    except (learning.Problem,OSError,ValueError):
                        local_hits=[]
                    if local_hits and all(r['metadata']['kind']=='personal' for r in local_hits):
                        stats['learning']=dict(operation='recall',ms=round((time.monotonic()-lookup_start)*1000))
                        direct=learning.describe_hits(local_hits,stats['learning'])
                        route,reason='local','Persönliche Notiz ohne Modell'
                if not direct and model is None:
                    route,reason='local','Kein Sprachmodell ausgewählt'
                    direct=('Die Geräteverbindung konnte nicht geprüft werden.' if stats.get('device_error')
                            else strings(self.settings.general['language'])['ui']['offline'])
                stats.update(route=route,route_initial=route,route_reason=reason,
                             prepared_ms=round((time.monotonic()-start)*1000))
                if direct:
                    job.stage=None
                    stats.update(finish='stop',basis='memory' if stats.get('learning') else 'facts',prompt_n=0,cache_n=0,predicted_n=0,
                                 prompt_ms=0,predicted_ms=0,prompt_tokens=0,completion_tokens=0)
                else:
                    job.stage='research' if evidence else 'model'
                    history=chain([latest],frames) if latest else ()
                    notes=''
                    personal,rules=False,{}
                    if self.memory and (satellite or account) and not job.cancelled.is_set():
                        personal=learning.private_chat(self.store,chat,account,satellite)
                        endpoint=model.get('endpoint')
                        if getattr(getattr(endpoint,'url',None),'scheme',None)=='http' or str(endpoint).startswith('http://'):
                            personal=False
                            stats['personal_memory_blocked']=True
                        try:
                            rules=learning.policy(getattr(self.memory,'personal_store',self.store))['rules']
                            notes=self.memory.notes(question,personal,stats,rules)
                        except (OSError,ValueError,learning.Problem):
                            stats['memory_unavailable']=True
                    job.endpoint=model.get('endpoint',self.cfg.get('endpoint'))
                    job.key=model.get('key',self.key)
                    if self.direct or self.sources:
                        # Keep the existing turn history, never replay earlier live tool data.
                        history=((q,a,s,[],False) for q,a,s,_,_ in history)
                        wires={}
                        if (route=='C' and hub and not any(b['Quelle']=='inventory' for b in evidence)
                                and getattr(job.endpoint,'read_tools',False)):
                            wires=hub.research()
                        if remote and route=='C' and getattr(job.endpoint,'read_tools',False):
                            from .sources import combine
                            hub,wires=combine(hub,wires,remote,question,job.endpoint,stats)
                        stats['research_tools']=sorted(wires)
                    if hasattr(self.memory,'current_history'):
                        history=self.memory.current_history(history,personal,rules if not stats.get('memory_unavailable') else {})
                    body=self.model_request(model,limit,question,job,stats,hub,wires,
                                            self.store.history(chat,wires,history),evidence,notes)
            if command:
                private=learning.private_chat(self.store,chat,account,satellite)
            chat = self.store.begin(chat, chosen, question, ident, satellite)
            state, pieces = 'error', []
            try:
                emit({'chat':chat, 'turn':ident})
                if command:
                    stats['basis']='memory'
                    if job.cancelled.is_set():
                        direct=''
                    else:
                        direct=learning.run(self.store,self.memory,chat,question,command,private,ident,stats)
                elif isinstance(plan,str):
                    stats.update(action='denied',basis='switch',switch_proof='none')
                    direct=plan
                elif isinstance(plan,list):
                    direct=devices.answer(plan,hub,wires,job,stats,self.settings.general['language'])
                elif plan is not None:
                    point,value=plan
                    if value is None:
                        direct=devices.answer(point,hub,wires,job,stats,self.settings.general['language'])
                    else:
                        stats['basis']='switch'
                        direct=devices.switch(point,value,hub,job,stats)
                        binding=point if type(value) is bool else (point.get('dimmer') or {})
                        direct=proof.checked_write(direct,stats,binding.get('target'),value)
                elif desired is not None:
                    stats['basis']='switch'
                    direct=operate(hub if wires else None,job,desired,stats)
                    direct=proof.checked_write(direct,stats,OFFICE,desired)
                parts=(direct,) if direct or command else self.respond(body,job,stats,emit,hub,wires)
                for part in parts:
                    if job.cancelled.is_set():
                        break
                    if not part:
                        continue
                    if not pieces:
                        job.stage=None
                        stats['visible_ms'] = round((time.monotonic()-start)*1000)
                    pieces.append(part)
                    emit({'delta':part})
                if stats.get('finish') == 'length':
                    state = 'limited'
                elif stats.get('finish') == 'stop' and ''.join(pieces).strip():
                    state = 'done'
            except (BrokenPipeError, ConnectionResetError):
                state = 'interrupted'
            except (OSError, ValueError, TypeError, AttributeError, KeyError, http.client.HTTPException):
                state = 'error'
            finally:
                with self.lock:
                    if job.cancelled.is_set():
                        state = 'cancelled'
                    stats['total_ms'] = round((time.monotonic()-start)*1000)
                    if getattr(job,'feedback',None):
                        stats['progress']=job.feedback
                    self.store.finish(ident, ''.join(pieces), state, stats)
                    if getattr(self,'publisher',None):
                        self.publisher.record(stats)
                    self.job = None
            emit({'state':state, 'stats':stats})
        finally:
            with self.lock:
                if self.job is job:
                    self.job = None

    def model_request(self,model,limit,question,job,stats,hub,wires,history,evidence,notes=''):
        system,revision,fingerprint=self.profile.prompt(model,self.settings.general['name'])
        stats.update(limit=limit,profile=revision,prefix=fingerprint,basis='window',
                     budget=model['context']-limit,sampling=model.get('options',model.get('sampling',{})),context=model['context'])
        messages=[dict(role='system',content=system)]
        remaining=8*1024*1024
        turns=[]
        for turn in history:
            remaining-=len(reads.compact(turn).encode())
            if remaining<0:
                stats['omitted']+=1
            else:
                turns.append(turn)
        stats['pairs']=len(turns)
        for turn in reversed(turns):
            messages.extend(turn)
        site=stats.get('satellite')
        if site and site['room'] and not site['explicit']:
            question+='\n[Standort des Sprachsatelliten, falls kein Raum genannt ist: '+json.dumps(site['room'],ensure_ascii=False)+']'
        question+=notes
        if evidence:
            stats['orientation']=context.presentation(evidence,self.settings.general['language'])
            question+=stats['orientation']
        messages.append(dict(role='user',content=question))
        body={**model.get('sampling',{}),'model':model['upstream'],'messages':messages,
              'max_tokens':limit,'stream':True,'cache_prompt':True,
              'stream_options':{'include_usage':True},'sse_ping_interval':1}
        if hasattr(job.endpoint,'api'):
            # The transport adds explicitly enabled options in the provider's wire format.
            for field in ('cache_prompt','stream_options','sse_ping_interval'):
                body.pop(field,None)
        if wires:
            offered,_=catalog.project(hub,wires)
            body.update(tools=offered,tool_choice='auto')
            if not self.direct and not self.sources:
                body['parallel_tool_calls']=True
        if not self.fit(body,job,stats):
            raise ValueError('context')
        return body

    def fit(self,body,job,stats):
        """Use actual template tokens near the context boundary. Never split history pairs."""
        messages=body['messages']
        def fits():
            # Fast path for short prompts. Full JSON bytes overestimate Qwen BPE;
            # allow template expansion. Large requests use the server's tokenizer.
            if len(json.dumps(body,ensure_ascii=False).encode())*2 < stats['budget']:
                return True
            if hasattr(job.endpoint,'api') and not job.endpoint.no_load:
                # Non-llama providers need not expose tokenisation or template APIs.
                stats['basis']='estimate'
                return False
            stats['basis']='tokens'
            count=prompt_tokens(job.endpoint,job.key,body,job)
            stats['measured_prompt']=count
            return count<=stats['budget']
        if fits():
            return True
        # Keep fresh evidence ahead of older history. A later fit may end
        # in a tool result, so always locate the actual current user message.
        if not stats['pairs']:
            return self.drop_note(messages,stats) and fits()
        previous=messages[:]
        boundaries=[i for i,m in enumerate(messages) if m['role']=='user']
        lo,hi=1,len(boundaries)-1
        while lo<hi:
            mid=(lo+hi)//2
            messages[1:]=previous[boundaries[mid]:]
            if fits():
                hi=mid
            else:
                lo=mid+1
        messages[1:]=previous[boundaries[lo]:]
        stats['omitted']+=lo
        stats['pairs']-=lo
        return fits() or (self.drop_note(messages,stats) and fits())

    @staticmethod
    def drop_note(messages,stats):
        note=stats.pop('orientation',None)
        if not note:
            return False
        user=next(m for m in reversed(messages) if m['role']=='user')
        user['content']=user['content'].removesuffix(note)
        stats.pop('references',None)
        stats['orientation_omitted']=True
        stats.update(route='C',route_reason='Belege außerhalb des Kontextbudgets')
        return True

    def respond(self,body,job,stats,emit,hub,wires):
        messages=body['messages']
        ids=set()
        pages={}
        closing=None
        while not job.cancelled.is_set():
            if closing:
                stats['closure']=closing
                for key in ('tools','tool_choice','parallel_tool_calls'):
                    body.pop(key,None)
                emit({'phase':'closing'})
            metric={}
            start=time.monotonic()
            intro=[]
            output=stream(job.endpoint,job.key,body,job,metric)
            for piece in proof.checked_text(output,stats):
                if job.cancelled.is_set():
                    return
                intro.append(piece)
                yield piece
            if job.cancelled.is_set():
                return
            calls=metric.pop('_calls',{})
            metric.update(ms=round((time.monotonic()-start)*1000),decisions=[])
            stats['model_rounds'].append(metric)
            stats['rounds']+=1
            for k in ('prompt_n','cache_n','predicted_n','prompt_ms','predicted_ms','prompt_tokens','completion_tokens'):
                if k in metric:
                    stats[k]=round(stats.get(k,0)+metric[k],2)
            for k in ('finish','http','predicted_per_second'):
                if k in metric:
                    stats[k]=metric[k]
            if 'first_ms' in metric:
                stats.setdefault('first_ms',metric['first_ms'])
            if stats.get('guard_reason')=='unverified_memory':
                stats.update(finish='stop')
                return
            if stats.get('guard_reason')=='unverified_switch':
                stats.update(finish='stop',switch_proof='none')
                return
            if not calls and metric.get('finish')!='tool_calls':
                return
            if (not calls or metric.get('finish')!='tool_calls' or not body.get('tools')
                    or sorted(calls)!=list(range(len(calls)))):
                metric['reject_reason']='incomplete'
                return
            # Correlation must be unambiguous before any dispatch.
            batch=[calls[i] for i in range(len(calls))]
            for call in batch:
                key=call['id']
                if not re.fullmatch(r'[\w.-]+',key) or key in ids:
                    metric['reject_reason']='call_id'
                    return
                ids.add(key)
            if stats.get('route')=='B':
                stats.update(route='C',route_reason='Gemma benötigt zusätzliche Recherche')
            if job.stage:
                job.stage='research'
            chunks=[]
            assistant=dict(role='assistant',content=''.join(intro),tool_calls=[])
            exchange=[assistant]
            if intro:
                yield '\n\n'
            for call in batch:
                if job.cancelled.is_set():
                    return
                def receipt(event):
                    event.update(at_ms=time.time_ns()//1000000,call_id=call['id'],round=stats['rounds'])
                    stats['actions'].append(event)
                    stats['action']=event['state']
                    if event['state'] in ('uncertain','denied','failed','missing'):
                        stats['partial']=True
                    emit({'action':event})
                started=time.monotonic()
                args,value,signature,offset=reads.run(hub,wires,call,job,receipt,pages)
                stats['tool_ms']+=round((time.monotonic()-started)*1000)
                if job.cancelled.is_set():
                    return
                name=call['name']
                metric['decisions'].append(dict(id=call['id'],name=name,args=args))
                assistant['tool_calls'].append(dict(id=call['id'],type='function',function=dict(
                    name=name,arguments=reads.compact(args))))
                if signature and not offset and self.sources:
                    view=reads.title_view(getattr(job,'question',''),value)
                    if view!=value:
                        stats.setdefault('title_views',[]).append(dict(source=name,before=len(value),after=len(view)))
                        value=view
                msg=dict(role='tool',tool_call_id=call['id'],name=name,content=value)
                exchange.append(msg)
                if signature:
                    chunks.append((msg,signature,offset))
            messages.extend(exchange)
            # Keep completed reads even if the next template measurement fails.
            stats['exchange'].extend(exchange)
            # Same template, tools and prefix as the round that just ran. Count
            # only the appended exchange conservatively, as in fit(). Recheck
            # the full template near the boundary or without server usage.
            prefix=metric.get('prompt_tokens')
            fits=(type(prefix) is int and prefix>0 and
                  prefix+2*len(json.dumps(exchange,ensure_ascii=False).encode()) < stats['budget'])
            if not fits and not self.fit(body,job,stats) and not self.paginate(body,job,stats,pages,chunks):
                stats['finish']='length'
                return
            if stats.get('omitted_rounds'):
                # Only close when even the model's own call chain without
                # result payloads no longer fits the actual input window.
                pos=max(i for i,m in enumerate(messages) if m['role']=='user')
                chain=[dict(m,content='') if m['role']=='tool' else m for m in stats['exchange']]
                if not self.fit(dict(body,messages=messages[:pos+1]+chain),job,dict(stats)):
                    closing='context'

    def paginate(self,body,job,stats,pages,chunks):
        """Only on real context overflow. Lossless JSON slices, no ranking or field selection."""
        stats['partial']=True
        # Release only complete previous rounds, also when the latest result
        # was a transport error with no pageable payload.
        messages=body['messages']
        user=max(i for i,m in enumerate(messages) if m['role']=='user')
        while True:
            end=user+2+len(messages[user+1]['tool_calls'])
            if end>=len(messages):
                break
            del messages[user+1:end]
            stats['omitted_rounds']=stats.get('omitted_rounds',0)+1
            if self.fit(body,job,stats):
                return True
        for msg,signature,offset in sorted(chunks,key=lambda c:len(c[0]['content']),reverse=True):
            catalog.offer_cursor(body['tools'],msg['name'])
            raw=msg['content']
            def part(n):
                return reads.compact(dict(json_fragment=raw[:n],offset=offset,
                                          next_core_offset=offset+n,total=offset+len(raw)))
            msg['content']=part(1)
            if not self.fit(body,job,stats):
                pages[signature,offset+1]=raw[1:]
                continue
            lo,hi=1,len(raw)
            while hi-lo>1:
                mid=(lo+hi)//2
                msg['content']=part(mid)
                if self.fit(body,job,stats):
                    lo=mid
                else:
                    hi=mid
            msg['content']=part(lo)
            pages[signature,offset+lo]=raw[lo:]
            return self.fit(body,job,stats)
        return False
