"""Dry run only. Build an isolated store from exported records, never contact a service."""
import json
import tempfile
import uuid
from pathlib import Path
from james import library, learning
from james.store import Store


def rehearse(active,legacy,mapping,policies):
    """Validate identities, metadata and rule ownership. Never guess a legacy owner."""
    if len(set(mapping.values()))!=len(mapping) or any(type(i)!=int or i<1 for i in mapping.values()):
        raise ValueError('account mapping')
    if set(mapping)!=set(policies) or 'shared' in mapping:
        raise ValueError('missing or ambiguous policy')
    with tempfile.TemporaryDirectory() as temp:
        base=Path(temp)
        store=Store(base/'stage.sqlite')
        library.initialize(store)
        expected={}
        for owner,uid in mapping.items():
            directory=base/'members'/str(uid)
            directory.mkdir(parents=True)
            local=Store(directory/'local.sqlite')
            policy=policies[owner]
            path=directory/'learning.json'
            path.write_text(json.dumps(policy),encoding='utf8')
            read=learning.policy(local)
            if any(read[k]!=policy[k] for k in ('revision','rules')):
                raise ValueError('rules')
        with store.db() as db:
            for old,items in [(True,legacy),(False,active)]:
                for item in items:
                    ident=str(uuid.UUID(item['id']))
                    m=dict(item['metadata'])
                    raw=item['text']
                    if old:
                        scope='legacy'
                        m=dict(kind='legacy',owner='unknown',original=m)
                    else:
                        uuid.UUID(m['revision'])
                        if m['kind']=='solution' and m['owner']=='shared' and m.get('privacy','normal')=='normal':
                            scope='shared'
                        elif m['kind'] in ('personal','solution') and m['owner'] in mapping:
                            scope='user:'+str(mapping[m['owner']])
                        else:
                            raise ValueError('unmapped owner')
                        m.update(original_owner=m['owner'],owner=scope)
                        library.names(json.loads(m.get('subjects_json','[]')))
                    expected[ident]=(scope,raw,m)
                    db.execute('INSERT INTO memories(id,scope,body,meta) VALUES(?,?,?,?)',
                               (ident,scope,raw,json.dumps(m)))
                    if not old and m.get('privacy','normal')=='normal':
                        for key in library.terms(raw+' '+m.get('topic',''))-library.terms(m.get('reported_by','')):
                            db.execute('INSERT INTO memory_terms(term,entry) VALUES(?,?)',(key,ident))
        with store.db() as db:
            actual={r[0]:(r[1],r[2],json.loads(r[3])) for r in db.execute('SELECT id,scope,body,meta FROM memories')}
            if actual!=expected or db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':
                raise ValueError('readback')
            for (ident,) in db.execute('SELECT DISTINCT entry FROM memory_terms'):
                if actual[ident][0]=='legacy' or actual[ident][2].get('privacy')=='private':
                    raise ValueError('unexpected recall')
        return dict(accounts=len(mapping),active=len(active),legacy=len(legacy))
