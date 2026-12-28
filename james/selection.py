"""One local, revisioned selection. A failed refresh never implies withdrawal."""
import json,uuid
from contextvars import ContextVar
from . import accounts
actor=ContextVar('account',default=None)
from datetime import datetime,timezone
from .direct import Direct, capabilities, sender, input_valid
from .hub import Denied


class SatelliteAccess:
    # Created only after mutual TLS and serial verification. Recheck before writing.
    def __init__(self,bridge,key,row):
        self.bridge,self.key,self.row=bridge,key,row

    def level(self):
        row=self.bridge.core.voices.cfg['items'].get(self.key)
        if row is not self.row or not row.get('enabled') or not row.get('serial'):
            return 'none'
        if 'uid' in row:  # Existing installations retain their previous restrictions.
            from .voice_bridge import accounts_allowed
            if row['uid'] not in accounts_allowed():
                return 'none'
            return accounts.access(row['uid'])
        return 'control'  # Only the grants in the shared selection apply.


def access_level():
    who=actor.get()
    if isinstance(who,SatelliteAccess):
        return who.level()
    return accounts.access(who) if who is not None else 'control'


class Selection:
    def __init__(self,store,api):
        self.store,self.api=store,api
        with store.db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS selection(id INTEGER PRIMARY KEY CHECK(id=1),revision INTEGER NOT NULL,body TEXT NOT NULL)')
            db.execute("INSERT OR IGNORE INTO selection VALUES(1,0,'{}')")
            db.execute('CREATE TABLE IF NOT EXISTS receipt(turn TEXT PRIMARY KEY)')

            db.execute('CREATE TABLE IF NOT EXISTS room_meta(id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL)')

    def metadata(self):
        with self.store.db() as db:
            row=db.execute('SELECT body FROM room_meta WHERE id=1').fetchone()
            return json.loads(row[0]) if row else dict(rooms=[],synced=None)

    def view(self):
        rev,rows=self.current()
        meta=self.metadata()
        rooms=set(meta['rooms'])
        points=[]
        for row in rows.values():
            p=row['point']
            g=row.get('grant') or {}
            if g.get('room'):
                rooms.add(g['room'])
            switch,dim=capabilities(p)
            base=dict(name=p['id'].split('.')[-1],aliases=[],function=p['role'],device=None,
                      article='',room='',read=False,write=False,dim=False)
            base.update(g)
            points.append(dict(p,**base,writable=switch,dimmer=dict(target=p['target'],binding=p['key']) if dim else None))
        return dict(points=points,rooms=sorted(rooms,key=str.casefold),revision=rev,synced=meta['synced'],
                    connected=self.api is not None)

    def manage(self,req):
        action=req['action']
        view=self.view()
        if action=='list':
            return view
        rev,rows=self.current()
        if rev!=req['revision'] or rev!=view['revision']:
            raise Denied()
        meta=dict(rooms=view['rooms'],synced=view['synced'])
        if action=='sync':
            if not self.api:
                raise Denied()
            self.sync()
            return self.view()
        if action=='measure':
            row=rows[req['key']]
            p=row['point']
            if (not self.api or not (row.get('grant') or {}).get('read')
                or self.api.snapshot().get(p['id'])!=p):
                raise Denied()
            r=self.api.state(p['id'])
            policy=row['grant'].get('report')
            valid=input_valid(policy,r) if policy else r['ack'] is True and not r.get('q') and r['value'] is not None
            info=dict(source=sender(r.get('reported_by')),quality=r.get('q'),stamp=r.get('ts'),ack=r.get('ack'),report=bool(policy))
            if not valid:
                return dict(info,unverified=True)
            return dict(info,text=str(r['value'])+' '+(p['unit'] or '')+' · '+datetime.fromtimestamp(r['ts']/1000,timezone.utc).isoformat())
        edit=req['edit']
        if action=='room':
            before,after=edit['from'],edit['to'].strip()
            if (before and before not in meta['rooms']) or (not after and not (before and edit.get('detach') is True)):
                raise Denied()
            if any(r!=before and r.casefold()==after.casefold() for r in meta['rooms']):
                raise Denied()
            if before:
                meta['rooms'].remove(before)
                for row in rows.values():
                    g=row.get('grant')
                    if g and g['room']==before:
                        g['room']=after
            if after:
                meta['rooms'].append(after)
        elif action=='device':
            if not self.api:
                raise Denied()
            device=edit['device']
            old={k for k,r in rows.items() if r.get('grant') and r['grant']['device']==device}
            if device is not None and not old:
                raise Denied()
            live=self.api.snapshot()
            if {p['key'] for p in live.values()}!=set(rows):
                raise Denied()
            if not edit['name'].strip() or (edit['room'] and edit['room'] not in meta['rooms']):
                raise Denied()
            if edit['article'] not in ('','der','die','das') or not isinstance(edit['aliases'],list):
                raise Denied()
            ident=device or uuid.uuid4().hex
            if not isinstance(edit['members'],list):
                raise Denied()
            for key in old:
                rows[key]['grant']=None
            for m in edit['members']:
                row=rows[m['key']]
                switch,dim=capabilities(row['point'])
                if row.get('grant') or not m['function'].strip() or any(type(m[k]) is not bool for k in ('read','write','dim')):
                    raise Denied()
                if (m['write'] and not switch or m['dim'] and (not dim or m.get('binding')!=m['key'])
                    or (m['write'] or m['dim']) and not m['read']):
                    raise Denied()
                report=m.get('report')
                if report is not None:
                    if (not isinstance(report,dict) or set(report)!={'source','maxAge'}
                            or not sender(report['source']) or row['point']['type']!='boolean'
                            or not m['read'] or m['write'] or m['dim']
                            or report['maxAge'] is not None and (type(report['maxAge']) is not int or report['maxAge']<=0)):
                        raise Denied()
                row['grant']=dict(device=ident,name=edit['name'].strip(),aliases=[a.strip() for a in edit['aliases'] if a.strip()],
                                  article=edit['article'],room=edit['room'],function=m['function'].strip(),
                                  read=m['read'],write=m['write'],dim=m['dim'],report=report)
        else:
            raise Denied()
        self._save(rev,rows,meta)
        if self.current()!=(rev+1,rows) or self.metadata()!=meta:
            raise Denied()
        return self.view()

    def current(self):
        with self.store.db() as db:
            revision,body=db.execute('SELECT revision,body FROM selection WHERE id=1').fetchone()
            return revision,json.loads(body)

    def sync(self):
        revision,old=self.current()
        if self.api.category not in self.api.categories():
            raise Denied()
        points=self.api.snapshot()
        fresh={p['key']:dict(point=p,grant=old.get(p['key'],{}).get('grant')) for p in points.values()}
        self._save(revision,fresh)
        return self.current()

    def _save(self,revision,selection,meta=None):
        if meta is None:
            meta=dict(rooms=self.view()['rooms'],synced=datetime.now(timezone.utc).isoformat())
        with self.store.db() as db:
            if not db.execute('UPDATE selection SET revision=revision+1,body=? WHERE id=1 AND revision=?',
                              (json.dumps(selection),revision)).rowcount:
                raise Denied()

            db.execute('INSERT INTO room_meta VALUES(1,?) ON CONFLICT(id) DO UPDATE SET body=excluded.body',(json.dumps(meta),))

    def reserve(self,turn,revision,key):
        if access_level()!='control':
            return False
        with self.store.db() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT body FROM selection WHERE id=1 AND revision=?',(revision,)).fetchone()
            if not row or not json.loads(row[0]).get(key,{}).get('grant'):
                return False
            return bool(db.execute('INSERT OR IGNORE INTO receipt VALUES(?)',(turn,)).rowcount)

    def __call__(self,job):
        revision,rows=self.current()
        level=access_level()
        grants={k:v['grant'] for k,v in rows.items() if v['grant'] and level!='none'}
        if level=='read':
            grants={k:dict(g,write=False,dim=False) for k,g in grants.items()}
        rooms=self.metadata()['rooms'] if grants and getattr(job,'source',None) else ()
        return Direct(self.api,job,grants,revision,self.reserve,rooms)
