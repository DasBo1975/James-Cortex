"""Single-operator conversation store. No long-term memory or tool state."""
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from . import context, proof


class Store:
    def __init__(self, path):
        self.path = path
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS chats(
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, model TEXT NOT NULL,
                    updated INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS turns(
                    seq INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE,
                    chat TEXT NOT NULL REFERENCES chats(id), model TEXT NOT NULL,
                    question TEXT NOT NULL, answer TEXT NOT NULL DEFAULT '',
                    state TEXT NOT NULL DEFAULT 'running', stats TEXT NOT NULL DEFAULT '{}');
                CREATE TABLE IF NOT EXISTS satellites(
                    mac TEXT PRIMARY KEY, name TEXT NOT NULL, room TEXT NOT NULL,
                    chat TEXT REFERENCES chats(id) ON DELETE SET NULL);
                CREATE TABLE IF NOT EXISTS voice_metrics(
                    turn TEXT PRIMARY KEY REFERENCES turns(id) ON DELETE CASCADE,
                    satellite TEXT NOT NULL, started INTEGER, stt INTEGER,
                    transport INTEGER, tts INTEGER, ready INTEGER, historic_name TEXT);
                CREATE TABLE IF NOT EXISTS speech_settings(
                    id INTEGER PRIMARY KEY CHECK(id=1), profile TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS speech_receipts(
                    turn TEXT PRIMARY KEY REFERENCES voice_metrics(turn) ON DELETE CASCADE,
                    receipt TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS by_chat ON turns(chat,seq);
            """)
            db.execute("UPDATE turns SET state='interrupted' WHERE state='running'")

    @contextmanager
    def db(self):
        con = sqlite3.connect(self.path, timeout=5)
        con.row_factory = sqlite3.Row
        try:
            con.execute('PRAGMA foreign_keys=ON')
            with con:
                yield con
        finally:
            con.close()

    def record_metrics(self, mac, turn, times):
        # No chat, target, action or execution status from the client.
        speech = None
        if isinstance(times,dict) and 'speech' in times:
            times = times.copy()
            speech = times.pop('speech')
            markers=None
            if isinstance(speech,dict) and 'markers' in speech:
                speech=speech.copy()
                markers=speech.pop('markers')
                if (not isinstance(markers,dict) or not set(markers)<={'notice_fetch','notice_end','answer_fetch'}
                        or any(type(ms) is not int or not 0<=ms<2**53 for ms in markers.values())):
                    raise ValueError()
            if (not isinstance(speech,dict) or set(speech)!={'engine','voice','fallback'}
                    or speech['engine'] not in ('piper','supertonic')
                    or type(speech['fallback']) is not bool or not isinstance(speech['voice'],str)):
                raise ValueError()
            if markers is not None:
                speech['markers']=markers
        fields=('started','stt','transport','tts','ready')
        if not isinstance(times,dict) or set(times)!=set(fields):
            raise ValueError()
        values=[times[k] for k in fields]
        if any(type(n) is not int or not 0<=n<2**53 for n in values):
            raise ValueError()
        with self.db() as db:
            if not db.execute("""
                INSERT INTO voice_metrics(turn,satellite,started,stt,transport,tts,ready)
                SELECT id,?,?,?,?,?,? FROM turns
                WHERE id=? AND json_extract(stats,'$.voice.source')=?
                AND state IN ('done','limited')
            """,(mac,*values,turn,mac)).rowcount:
                raise ValueError()

            if speech:
                db.execute('INSERT INTO speech_receipts VALUES(?,?)',(turn,json.dumps(speech)))

    @staticmethod
    def read_diagnostics(path):
        from contextlib import closing
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
            db.row_factory=sqlite3.Row
            return Store.diagnostics_rows(db)

    def voice_diagnostics(self):
        with self.db() as db:
            return self.diagnostics_rows(db)

    @staticmethod
    def diagnostics_rows(db):
        rows=db.execute("""
            SELECT s.receipt speech,t.id,t.question,t.answer,t.state,m.*,json_extract(stats,'$.satellite') site,
                json_extract(stats,'$.voice') voice,json_extract(stats,'$.route') route,
                json_extract(stats,'$.route_reason') reason,json_extract(stats,'$.total_ms') core,
                json_extract(stats,'$.rounds') rounds,json_extract(stats,'$.action') outcome,
                json_extract(stats,'$.actions') calls,json_extract(stats,'$.guard_reason') guard,
                json_extract(stats,'$.switch_proof') proof
            FROM turns t LEFT JOIN voice_metrics m ON t.id=m.turn LEFT JOIN speech_receipts s ON t.id=s.turn
            WHERE json_type(stats,'$.satellite')='object' OR json_type(stats,'$.voice')='object'
            ORDER BY t.seq DESC
        """)
        items=[]
        for row in rows:
            site=json.loads(row['site'] or '{}')
            voice=json.loads(row['voice'] or '{}')
            events=json.loads(row['calls'] or '[]')
            act=next((x for x in events if x.get('kind') in ('switch','dim')), {})
            name=site.get('name') or voice.get('name')
            device=voice.get('device') or row['historic_name'] or act.get('target')
            receipt={k:act[k] for k in ('kind','requested','attempted','submitted','state','reason','ms',
                                         'before','after','raw_expected') if k in act}
            items.append(dict(id=row['id'],name=name,room=site.get('room',voice.get('room')),
                source=row['satellite'] or voice.get('source') or name,
                explicit=site.get('explicit'),started=row['started'],received=voice.get('received'),
                question=row['question'],answer=row['answer'],state=row['state'],
                route=row['route'],rounds=row['rounds'],reason=row['reason'],device=device,
                location=voice.get('location'),intent=voice.get('intent'),value=voice.get('value'),
                outcome=row['outcome'],receipt=receipt,speech=json.loads(row['speech'] or 'null'),
                switchProof=row['proof'] or proof.status(events),guard=row['guard'],
                reads=[{k:a.get(k) for k in ('kind','state','tool')} for a in events
                       if a.get('kind') not in ('switch','dim','catalog') and
                       a.get('state') in ('confirmed','failed','denied','uncertain','missing')],
                times={k:row[k] if row[k] is not None else voice.get(k) for k in ('stt','core','transport','tts','ready')}))
            if not items[-1]['speech'] and voice.get('engine'):
                items[-1]['speech']=dict(engine=voice['engine'],voice=voice.get('speaker',''),fallback=voice.get('fallback',False))
        return items

    def satellites(self):
        with self.db() as db:
            return [dict(row) for row in db.execute('SELECT mac,name,room FROM satellites ORDER BY name')]

    def satellite(self, mac):
        with self.db() as db:
            row=db.execute('SELECT s.*, c.model FROM satellites s LEFT JOIN chats c ON c.id=s.chat '
                           'WHERE mac=?', (mac,)).fetchone()
            return dict(row) if row else None

    def save_satellite(self, mac, name, room, create):
        with self.db() as db:
            if create:
                db.execute('INSERT INTO satellites(mac,name,room) VALUES(?,?,?)',(mac,name,room))
            elif not db.execute('UPDATE satellites SET name=?,room=?,chat=CASE WHEN room=? THEN chat END '
                                'WHERE mac=?',(name,room,room,mac)).rowcount:
                raise KeyError(mac)

    def move_satellites(self, old, new):
        with self.db() as db:
            db.execute('UPDATE satellites SET room=?,chat=NULL WHERE room=?',(new,old))

    def chats(self):
        with self.db() as db:
            return [dict(r) for r in db.execute('SELECT * FROM chats ORDER BY updated DESC')]

    def search_chats(self, query):
        term=query.strip().casefold()
        with self.db() as db:
            return list(dict.fromkeys(r['id'] for r in db.execute(
                'SELECT c.id,c.title,t.question,t.answer FROM chats c LEFT JOIN turns t ON t.chat=c.id')
                if any(term in (r[k] or '').casefold() for k in ('title','question','answer'))))

    def remove_chats(self, snapshot):
        """One account store only. Roll back the entire selection on stale or unknown IDs."""
        if not isinstance(snapshot,dict) or not snapshot:
            raise ValueError()
        with self.db() as db:
            for ident,version in snapshot.items():
                if not isinstance(version,str) or len(ident)!=32:
                    raise ValueError()
                row=db.execute('SELECT updated FROM chats WHERE id=?',(ident,)).fetchone()
                if not row or str(row['updated'])!=version or db.execute(
                        "SELECT 1 FROM turns WHERE chat=? AND state='running'",(ident,)).fetchone():
                    raise ValueError()
                db.execute('DELETE FROM turns WHERE chat=?',(ident,))
                if db.execute('DELETE FROM chats WHERE id=? AND updated=?',(ident,row['updated'])).rowcount!=1:
                    raise ValueError()

    def get(self, chat):
        with self.db() as db:
            row = db.execute('SELECT * FROM chats WHERE id=?', (chat,)).fetchone()
            if not row:
                raise KeyError(chat)
            rows = db.execute('SELECT * FROM turns WHERE chat=? ORDER BY seq', (chat,))
            return dict(row, turns=[dict(t, stats=json.loads(t['stats'])) for t in rows])

    def begin(self, chat, model, question, turn, satellite=None):
        now = time.time_ns()
        with self.db() as db:
            if not chat:
                chat = uuid.uuid4().hex
                db.execute('INSERT INTO chats VALUES(?,?,?,?)',
                           (chat, ' '.join(question.split())[:72], model, now))
            elif not db.execute('UPDATE chats SET updated=?,model=? WHERE id=?',
                                (now, model, chat)).rowcount:
                raise KeyError(chat)
            db.execute('INSERT INTO turns(id,chat,model,question) VALUES(?,?,?,?)',
                       (turn, chat, model, question))
            if satellite and not db.execute(
                    'UPDATE satellites SET chat=? WHERE mac=? AND room=? AND chat IS ?',
                    (chat,satellite['mac'],satellite['room'],satellite['chat'])).rowcount:
                raise ValueError('Satellit wurde geändert')
        return chat

    def finish(self, turn, answer, state, stats):
        with self.db() as db:
            db.execute('UPDATE turns SET answer=?,state=?,stats=? WHERE id=?',
                       (answer, state, json.dumps(stats, ensure_ascii=False), turn))

    def frames(self, chat, wires):
        # Newest first. The caller budgets whole turns including paired tool results.
        if not chat:
            return
        with self.db() as db:
            rows=db.execute("""SELECT question,CASE WHEN state='guarded' THEN '' ELSE answer END,stats
                               FROM turns WHERE chat=? AND state IN ('done','guarded') ORDER BY seq DESC""",(chat,))
            for question,answer,raw in rows:
                saved=json.loads(raw)
                exchange=saved.get('exchange',[])
                # Do not feed previous unverified claims back into the model as facts.
                if saved.get('rounds') and proof.claims_change(answer):
                    answer='[Keine Schaltung nachgewiesen.]'
                # Preserve the stored conversation. Do not replay revoked calls or
                # use an assistant's narrative as evidence for another read.
                if wires is not None and exchange:
                    # Preserve a correlated denial in a mixed batch. No data
                    # was returned by that rejected call.
                    denied={a.get('call_id') for a in saved.get('actions',[])
                            if a.get('state')=='denied' and a.get('kind')=='invalid'}
                    if any(m.get('name') not in wires and m.get('tool_call_id') not in denied
                           for m in exchange if m['role']=='tool'):
                        exchange=[]
                allowed=wires and saved.get('orientation_tools') and all(w in wires for w in saved['orientation_tools'])
                yield question,answer,saved,exchange,allowed

    def history(self, chat, wires=None, frames=None):
        for question,answer,saved,exchange,allowed in (self.frames(chat,wires) if frames is None else frames):
            # Keep administration visible in the UI only. A note may have been
            # marked private or deleted since the original turn.
            if 'learning' in saved:
                continue
            if allowed and saved.get('references') and not saved.get('local_inventory'):
                question+=saved.get('orientation','')
            # Never split an assistant/tool batch. Only completed discovery
            # rounds are disposable. Raw receipts remain in SQLite.
            confirmed={a.get('call_id') for a in saved.get('actions',[]) if a.get('state')=='confirmed'}
            if confirmed and exchange:
                exchange=context.compact_history(exchange,confirmed)
            for msg in exchange:
                if msg['role']=='assistant' and msg.get('content'):
                    answer=answer.lstrip().removeprefix(msg['content'].strip()).lstrip()
            yield [dict(role='user',content=question), *exchange, dict(role='assistant',content=answer)]
