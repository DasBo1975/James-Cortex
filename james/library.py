"""Embedded implementation of the Memory Core contract for authenticated installations."""
import hashlib
import json
import re
import sqlite3
import unicodedata
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from .memory import Memory, Problem
from . import meaning


def initialize(store):
    with store.db() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS memories(
          id TEXT PRIMARY KEY, scope TEXT NOT NULL, body TEXT NOT NULL, meta TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS memory_scope ON memories(scope);
        CREATE TABLE IF NOT EXISTS memory_terms(
          term TEXT NOT NULL, entry TEXT NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
          PRIMARY KEY(term,entry));
        CREATE INDEX IF NOT EXISTS memory_entry ON memory_terms(entry);
        """)


def canonical(text):
    return ' '.join(unicodedata.normalize('NFC',text).casefold().split()).rstrip('.!')


def terms(text):
    stop=set('der die das den dem ein eine einen einer ich mir mich mein meine meinen ist bin und zu mit für am im es in an bitte was wie welche welchen welcher du dein ich er sie wir über weißt gern gerne mag habe hat sind the of a an my is i you to for what do about and are'.split())
    return {t for t in re.findall(r'\w+',canonical(text)) if len(t)>1 and t not in stop}


def names(values):
    result={}
    if not isinstance(values,list):
        raise Problem(422)
    for value in values:
        name=' '.join(unicodedata.normalize('NFC',value).split())
        if not any(c.isalnum() for c in name) or not all(c.isalnum() or c in " _-.'’" for c in name):
            raise Problem(422)
        result.setdefault(name.casefold(),name)
    return list(result.values())


def record(row):
    return dict(id=row[0],text=row[1],metadata=json.loads(row[2]))


class Library(Memory):
    def __init__(self,store,uid,author,admin=False):
        self.store=self.personal_store=store
        self.account=None if uid is None else 'user:'+str(int(uid))
        self.fallback=author
        self.admin=admin

    @property
    def author(self):
        from .learning import policy
        return policy(self.personal_store).get('author') or self.fallback or 'Kontoinhaber'

    def get(self,db,ident,legacy=False):
        scope='legacy' if legacy and self.admin else self.account
        row=db.execute('SELECT id,body,meta,scope FROM memories WHERE id=? AND scope IN (?,?)',
                       (str(uuid.UUID(ident)),scope,scope if legacy else 'shared')).fetchone()
        if not row or legacy and not self.admin:
            raise Problem(404)
        result=record(row)
        if legacy:
            result['metadata']=dict(kind='legacy',owner='unknown',origin='Altbestand')
        return result

    def personal(self,db):
        return [r for r in map(record,db.execute('SELECT id,body,meta FROM memories WHERE scope=?',
                    (self.account,))) if r['metadata']['kind']=='personal']

    def compare(self,db,text):
        rows=self.personal(db)
        keys={meaning.stem(k) for k in terms(text)}
        exact,related=[],[]
        for row in rows:
            if canonical(row['text'])==canonical(text):
                exact.append(row)
            elif keys & {meaning.stem(k) for k in terms(row['text'])}:
                related.append(row)
        stamps=sorted((r['id'],r['metadata']['revision']) for r in rows)
        return dict(snapshot=hashlib.sha256(repr(stamps).encode()).hexdigest(),exact=exact,related=related)

    def change(self,db,ident,b):
        old=self.get(db,ident)['metadata'] if ident else {}
        if old.get('owner')=='shared' and not self.admin:
            raise Problem(403)
        if ident and old['revision']!=b.get('revision'):
            raise Problem(409)
        kind=b['kind']
        private=b.get('privacy',old.get('privacy','normal'))
        if kind not in ('personal','solution','house') or private not in ('normal','private'):
            raise Problem(422)
        if (kind!='personal' and not self.admin) or (kind=='house' and private!='normal'):
            raise Problem(403)
        if b.get('source'):
            self.get(db,b['source'],True)
        scope='shared' if kind!='personal' and private=='normal' else self.account
        text=b['text'].strip()
        topic=b.get('topic','').strip() or 'Allgemein'
        if not 1<=len(text)<=1500 or len(topic)>64:
            raise Problem(422)
        persons=names(b.get('subjects',[]))
        if kind!='personal' and persons:
            raise Problem(422)
        if kind=='personal':
            result=self.compare(db,text)
            if any(r['id']!=ident for r in result['exact']):
                raise Problem(409)
            if b.get('turn') and (private!='normal' or old.get('privacy')=='private' or
                    old.get('kind','personal')!='personal' or result['snapshot']!=b.get('snapshot')):
                raise Problem(409)
        stamp=datetime.now(timezone.utc).isoformat()
        meta=dict(kind=kind,owner=scope,subjects_json=json.dumps(persons,ensure_ascii=False),
                  privacy=private,reported_by=self.author,topic=topic,revision=str(uuid.uuid4()),
                  created=old.get('created',stamp),modified=stamp,version=old.get('version',0)+1,
                  origin='James Cortex',reliability='Angabe von '+self.author)
        if any(n.casefold()!=self.author.casefold() for n in persons):
            meta['reliability']+=' · keine Bestätigung der anderen Personen'
        if ident:
            meta['previous_revision']=old['revision']
            for field in ('source_id','valid_from','valid_to'):
                if field in old:
                    meta[field]=old[field]
            if old['kind']==kind and 'category' in old:
                meta['category']=old['category']
            meta['origin']='In James Cortex bearbeitet'
        if b.get('source'):
            meta.update(source_id=b['source'],origin='Geprüfte Kopie aus dem Altbestand')
        if b.get('turn'):
            meta.update(turn=b['turn'],category=b['category'],origin='Ausdrücklicher Auftrag im Textchat')
            meta.update(original=b['original'],assistant=b['assistant'],collective=b['collective'],
                        confirmed_at=stamp,source_account=self.account)
        elif ident and kind=='personal' and old.get('kind')=='personal' and old.get('owner')==scope:
            for field in ('original','assistant','source_account','collective','confirmed_at'):
                if field in old:
                    meta[field]=old[field]
        if ident:
            db.execute('UPDATE memories SET scope=?,body=?,meta=? WHERE id=?',(scope,text,json.dumps(meta),ident))
            db.execute('DELETE FROM memory_terms WHERE entry=?',(ident,))
        else:
            ident=str(uuid.uuid4())
            db.execute('INSERT INTO memories(id,scope,body,meta) VALUES(?,?,?,?)',(ident,scope,text,json.dumps(meta)))
        if private=='normal':
            for key in terms(text+' '+topic)-terms(meta['reported_by']):
                db.execute('INSERT INTO memory_terms(term,entry) VALUES(?,?)',(key,ident))
        return dict(id=ident,text=text,metadata=meta)

    def current_history(self,history,personal,rules):
        """Do not replay responses derived from revoked, changed or forgotten notes."""
        from .learning import allowed
        seen={}
        for frame in history:
            valid=True
            for ref in frame[2].get('memory_refs',[]):
                key=ref['id']
                if key not in seen:
                    try:
                        m=self.manage(dict(action='detail',id=key))['metadata']
                        visible=m['owner']=='shared' or (personal and m['owner']==self.account)
                        seen[key]=m['revision'] if visible and allowed(m,rules) else None
                    except (Problem,KeyError,ValueError,OSError):
                        seen[key]=None
                if not seen[key] or seen[key]!=ref.get('revision'):
                    valid=False
                    break
            if valid:
                yield frame

    def recall(self,db,text,personal,rules):
        from .learning import allowed, prefix
        keys=terms(re.sub('^'+prefix(),'',text.strip(),flags=re.I))-terms(self.author)-meaning.WEAK
        if not keys:
            return []
        scopes=('shared',self.account if personal else 'shared')
        vocabulary={r[0] for r in db.execute("""SELECT DISTINCT t.term FROM memory_terms t
                      JOIN memories m ON m.id=t.entry WHERE m.scope IN (?,?)""",scopes)}
        matched=meaning.weights(keys,vocabulary)
        keys=sorted(matched)
        rows=[]
        for start in range(0,len(keys),400):
            part=keys[start:start+400]
            sql="""SELECT m.id,m.body,m.meta FROM memories m JOIN memory_terms t ON t.entry=m.id
                   WHERE m.scope IN (?,?) AND t.term IN ("""+','.join('?' for _ in part)+')'
            rows.extend(map(record,db.execute(sql,('shared',self.account if personal else 'shared',*part))))
        hits={r['id']:r for r in rows if r['metadata'].get('privacy')!='private'
              and (rules is None or allowed(r['metadata'],rules))}
        from itertools import islice
        selected=list(islice(meaning.ranked(hits.values(),matched,terms),3))
        if re.search(r'(?i)\b(?:wir|uns|unser\w*)\b',text):
            for hit in selected:
                # The question is not evidence that the author shares this fact.
                hit['indirect']=True
        return selected

    def browse(self,db,data):
        q=SimpleNamespace(**dict(dict(area='active',size=25,page=1,query='',topic='',owner='',group='topic',order='recent'),**data))
        if q.size not in (25,50,100) or type(q.page)!=int or q.page<1 or q.area not in ('personal','active','solution','house','legacy','proposal'):
            raise ValueError()
        counts=dict(personal=0,solution=0,house=0,legacy=0,proposal=0)
        active,legacy=[],[]
        for ident,raw,meta,scope in db.execute('SELECT id,body,meta,scope FROM memories WHERE scope IN (?,?,?)',
                (self.account,'shared','legacy' if self.admin else 'shared')):
            m=json.loads(meta)
            kind=m['kind']
            counts[kind]+=1
            if kind=='legacy' and q.area!='legacy':
                continue
            people=json.loads(m.get('subjects_json','[]'))
            text=' '.join(raw.split())
            row=dict(id=ident,title=text[:120]+('…' if len(text)>120 else ''),kind=kind,owner=scope,
                     topic=m.get('topic',''),modified=m.get('modified',''),privacy=m.get('privacy','normal'),
                     subjects=people,group_name=' · '.join(people) or 'Ohne Person')
            target=legacy if kind=='legacy' else active
            target.append((row,' '.join((text,row['topic'],m.get('origin',''),*people)).casefold()))
        items=legacy if q.area=='legacy' else active
        counts['active']=len(active)
        subset=[(row,text) for row,text in items if row['kind']==q.area
                or (q.area=='active' and row['kind'] in ('personal','solution','house'))]
        topics=sorted({row['topic'] for row,_ in subset},key=str.casefold)
        terms=q.query.casefold().split()
        people=sorted(set([n for row,_ in active for n in row['subjects']]),key=str.casefold)
        def matches(row):
            if q.owner.startswith('person:'):
                return q.owner[7:].casefold() in [n.casefold() for n in row['subjects']]
            if q.owner=='unknown':
                return not row['subjects']
            return not q.owner or q.owner==row['owner']
        rows=[row for row,text in subset if (not q.topic or q.topic==row['topic'])
              and matches(row) and all(t in text for t in terms)]
        rows.sort(key=lambda r:r['id'])
        rows.sort(key=lambda r:r['title'].casefold() if q.order=='title' else r['modified'],
                  reverse=q.order=='recent')
        if q.group:
            group='group_name' if q.group=='owner' else q.group
            rows.sort(key=lambda r:(r[group].casefold(),r[group]))
        pages=max(1,(len(rows)+q.size-1)//q.size)
        page=min(q.page,pages)
        start=(page-1)*q.size
        return dict(items=rows[start:start+q.size],total=len(rows),counts=counts,topics=topics,people=people,
                    page=page,pages=pages)

    def call(self,role,method,path,body=None,timeout=15):
        try:
            with self.store.db() as db:
                if role=='write':
                    if isinstance(db,sqlite3.Connection):
                        db.execute('BEGIN IMMEDIATE')
                    else:
                        db.execute('LOCK TABLE memories IN SHARE ROW EXCLUSIVE MODE')
                    if method=='DELETE':
                        ident,revision=path.split('/')[-1].split('?revision=')
                        meta=self.get(db,ident)['metadata']
                        if meta['owner']=='shared' and not self.admin:
                            raise Problem(403)
                        if revision!=meta['revision']:
                            raise Problem(409)
                        db.execute('DELETE FROM memories WHERE id=?',(ident,))
                        return dict(deleted=ident)
                    return self.change(db,path.split('/')[-1] if method=='PUT' else None,body)
                if path=='/search':
                    return dict(items=self.recall(db,body['query'],role=='manage',body.get('rules')))
                if role!='manage':
                    raise Problem(403)
                if path=='/compare':
                    return self.compare(db,body['query'])
                if path=='/browse':
                    return self.browse(db,body)
                if method=='GET' and path.startswith(('/entries/','/legacy/')):
                    return self.get(db,path.split('/')[-1],path.startswith('/legacy/'))
                raise Problem(400)
        except sqlite3.Error as exc:
            raise Problem() from exc
