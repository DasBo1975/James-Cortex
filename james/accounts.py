"""Local identity store. Only the installer creates a single-use first-registration row."""
import hashlib
import re
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager, closing
from http.cookies import SimpleCookie
from pathlib import Path

DB = Path('/var/lib/james-core/accounts.sqlite')
COOKIE = '__Host-james'
limit = threading.BoundedSemaphore(2)
sessions = {}
attempts = {}
lock = threading.Lock()


@contextmanager
def db():
    with closing(sqlite3.connect(DB.as_uri()+'?mode=rw',uri=True)) as c, c:
        c.row_factory = sqlite3.Row
        yield c


def initialize():
    with DB.open('xb'):
        pass
    with db() as c:
        c.executescript("""
        CREATE TABLE policy(id INTEGER PRIMARY KEY CHECK(id=1), registration INTEGER NOT NULL CHECK(registration IN (0,1)));
        INSERT INTO policy VALUES(1,0);
        CREATE TABLE signin(id INTEGER PRIMARY KEY CHECK(id=1), listing INTEGER NOT NULL CHECK(listing IN (0,1)));
        INSERT INTO signin VALUES(1,1);
        CREATE TABLE bootstrap(id INTEGER PRIMARY KEY CHECK(id=1));
        INSERT INTO bootstrap VALUES(1);
        CREATE TABLE users(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE COLLATE NOCASE,
          salt BLOB, verifier BLOB, admin INTEGER, status TEXT, devices TEXT NOT NULL DEFAULT 'none',
          ui_language TEXT CHECK(ui_language IN ('de','en')));
        """)


def state(c):
    # Fail closed even for an empty database from a previous installation.
    p=c.execute('SELECT registration FROM policy WHERE id=1').fetchone()
    if not p or p[0] not in (0,1):
        raise sqlite3.DatabaseError('Missing registration policy')
    if c.execute("SELECT 1 FROM users WHERE admin=1 AND status='active'").fetchone():
        return dict(first=False, registration=bool(p[0]))
    if (p[0] or c.execute('SELECT 1 FROM users').fetchone()
            or c.execute("SELECT 1 FROM sqlite_sequence WHERE name='users'").fetchone()
            or (DB.parent/'setup.json').exists()
            or not c.execute('SELECT 1 FROM bootstrap WHERE id=1').fetchone()):
        raise sqlite3.DatabaseError('Inconsistent installation state')
    return dict(first=True,registration=False)


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def password(value,salt):
    with limit:
        return hashlib.scrypt(value.encode(),salt=salt,n=2**17,r=8,p=1,maxmem=192*1024**2)


def upgrade():
    # Older, already configured installations keep their accounts and roles.
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        if state(c)['first']:
            raise sqlite3.DatabaseError('Unconfigured installation')
        if 'ui_language' not in [r['name'] for r in c.execute('PRAGMA table_info(users)')]:
            c.execute("ALTER TABLE users ADD COLUMN ui_language TEXT CHECK(ui_language IN ('de','en'))")
        if 'devices' not in [r['name'] for r in c.execute('PRAGMA table_info(users)')]:
            c.execute("ALTER TABLE users ADD COLUMN devices TEXT NOT NULL DEFAULT 'none'")
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='signin'").fetchone():
            c.execute('CREATE TABLE signin(id INTEGER PRIMARY KEY CHECK(id=1), listing INTEGER NOT NULL CHECK(listing IN (0,1)))')
            c.execute('INSERT INTO signin VALUES(1,1)')


def listed(c):
    row=c.execute('SELECT listing FROM signin WHERE id=1').fetchone()
    return bool(row and row[0]==1)


def public_state():
    with db() as c:
        c.execute('BEGIN')
        result=state(c)
        if not result['first'] and listed(c):
            names=[r[0] for r in c.execute("SELECT name FROM users WHERE status='active' ORDER BY name COLLATE NOCASE")]
            if len(names)>1:
                result['names']=names
        return result


def cookie(headers):
    jar=SimpleCookie()
    try:
        jar.load(headers.get('Cookie',''))
        return digest(jar[COOKIE].value)
    except Exception:
        return None


def current(headers, touch=True):
    key=cookie(headers)
    now=time.monotonic()
    with lock:
        uid,start,last=sessions.get(key,(None,0,0))
        if not uid or now-start>=43200 or now-last>=1800:
            sessions.pop(key,None)
            return
        if touch:
            sessions[key]=(uid,start,now)
    with db() as c:
        return c.execute("SELECT id,name,admin,devices,ui_language FROM users WHERE id=? AND status='active'",(uid,)).fetchone()


def logout(headers):
    with lock:
        sessions.pop(cookie(headers),None)


def authenticate(action,d,ip):
    now=time.monotonic()
    with lock:
        for host,times in list(attempts.items()):
            if now-times[-1]>=60:
                attempts.pop(host)
        recent=[t for t in attempts.get(ip,[]) if now-t<60]
        if len(recent)>=10:
            return 'slow'
        attempts[ip]=recent+[now]
    name=d.get('name','').strip()
    pw=d.get('password','')
    if not re.fullmatch(r'[A-Za-z0-9._-]{3,48}',name) or not isinstance(pw,str) or not pw:
        return 'format'
    with db() as c:
        if action=='login':
            row=c.execute('SELECT * FROM users WHERE name=?',(name,)).fetchone()
            proof=password(pw,row['salt'] if row else bytes(16))
            if not row or not secrets.compare_digest(proof,row['verifier']) or row['status']!='active':
                return 'auth'
            c.execute('BEGIN IMMEDIATE')
            if not c.execute("SELECT 1 FROM users WHERE id=? AND verifier=? AND status='active'",(row['id'],row['verifier'])).fetchone():
                return 'auth'
            key=secrets.token_urlsafe(32)
            with lock:
                for k,(_,start,last) in list(sessions.items()):
                    if now-last>=1800 or now-start>=43200:
                        sessions.pop(k)
                sessions[digest(key)]=(row['id'],now,now)
            return {'key':key}
        c.execute('BEGIN IMMEDIATE')
        first=action=='claim'
        policy=state(c)
        if first and not policy['first']:
            return 'invalid'
        if not first and not policy['registration']:
            return 'closed'
        salt=secrets.token_bytes(16)
        try:
            c.execute('INSERT INTO users(name,salt,verifier,admin,status,devices) VALUES(?,?,?,?,?,\'control\')',
                      (name,salt,password(pw,salt),int(first),'active' if first else 'pending'))
        except sqlite3.IntegrityError:
            return 'taken'
        if first and c.execute('DELETE FROM bootstrap WHERE id=1').rowcount!=1:
            raise sqlite3.DatabaseError('First registration no longer available')
    return {}


class AccountError(ValueError):
    pass


def revoke(uid):
    with lock:
        for key,session in list(sessions.items()):
            if session[0]==uid:
                sessions.pop(key)


def set_language(uid,value):
    if value not in (None,'de','en'):
        raise ValueError()
    with db() as c:
        if c.execute("UPDATE users SET ui_language=? WHERE id=? AND status='active'",(value,uid)).rowcount!=1:
            raise ValueError()


def access(uid):
    with db() as c:
        r=c.execute("SELECT admin,devices FROM users WHERE id=? AND status='active'",(uid,)).fetchone()
        return ('control' if r['admin'] else r['devices']) if r else 'none'


def manage(d,actor=None):
    action=d.get('action')
    changed=None
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        if actor is not None and not c.execute("SELECT 1 FROM users WHERE id=? AND status='active' AND admin=1",(actor,)).fetchone():
            raise AccountError('denied')
        if action in ('listing','registration') and type(d.get('open')) is bool:
            sql='UPDATE signin SET listing=?' if action=='listing' else 'UPDATE policy SET registration=?'
            c.execute(sql,(int(d['open']),))
        elif action in ('create','edit','active','blocked','reject','delete','reset'):
            if action!='create':
                uid=int(d['id'])
                row=c.execute('SELECT name,status,admin FROM users WHERE id=?',(uid,)).fetchone()
                if not row:
                    raise AccountError('missingUser')
                changed=uid
            if action in ('edit','create'):
                name=d['name'].strip()
                if not re.fullmatch(r'[A-Za-z0-9._-]{3,48}',name):
                    raise AccountError('format')
                admin=d['role']=='admin'
                rights=d.get('devices','control') if action=='create' else d['devices']
                if d['role'] not in ('admin','member') or rights not in ('none','read','control'):
                    raise AccountError('denied')
                if c.execute('SELECT 1 FROM users WHERE name=? AND id<>?',(name,uid if action=='edit' else -1)).fetchone():
                    raise AccountError('taken')
            if action in ('create','reset'):
                if not isinstance(d.get('password'),str) or not d['password']:
                    raise AccountError('format')
                salt=secrets.token_bytes(16)
                proof=password(d['password'],salt)
            if action=='create':
                c.execute("INSERT INTO users(name,salt,verifier,admin,devices,status) VALUES(?,?,?,?,?,'active')",
                          (name,salt,proof,int(admin),rights))
            elif action=='edit':
                c.execute('UPDATE users SET name=?,admin=?,devices=? WHERE id=?',(name,int(admin),rights,uid))
            elif action=='reset':
                c.execute('UPDATE users SET salt=?,verifier=? WHERE id=?',(salt,proof,uid))
            elif action=='reject':
                if row['status']!='pending':
                    raise AccountError('denied')
                c.execute('DELETE FROM users WHERE id=?',(uid,))
            elif action=='delete':
                if d.get('confirm')!=row['name']:
                    raise AccountError('confirmName')
                c.execute('DELETE FROM users WHERE id=?',(uid,))
            else:
                c.execute('UPDATE users SET status=? WHERE id=?',(action,uid))
            if not c.execute("SELECT 1 FROM users WHERE admin=1 AND status='active'").fetchone():
                raise AccountError('lastAdmin')
        result=dict(listing=listed(c),registration=bool(c.execute('SELECT registration FROM policy').fetchone()[0]),
                    users=[dict(x) for x in c.execute('SELECT id,name,status,admin,devices FROM users ORDER BY id')],
                    signout=changed is not None and actor==changed)
    if changed is not None:
        revoke(changed)
    return result
