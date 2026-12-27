"""Inactive PostgreSQL profiles. No API in this module can switch the active store."""
from contextlib import closing,contextmanager
import ipaddress,json,os,re,secrets,socket,sqlite3,ssl,tempfile,threading,time
from . import pg

FIELDS=('host','port','database','user')
REQUIRED={'chats':'id title model updated','turns':'seq id chat model question answer state stats',
          'satellites':'mac name room chat','voice_metrics':'turn satellite started stt transport tts ready historic_name',
          'speech_settings':'id profile','speech_receipts':'turn receipt','preferences':'id body'}


@contextmanager
def connection(cfg):
    with tempfile.TemporaryDirectory() as folder:
        c=cfg.copy()
        if c.get('pem'):
            if 'PRIVATE KEY' in c['pem']:
                raise ValueError()
            ssl.create_default_context(cadata=c['pem'])
            path=os.path.join(folder,'ca.pem')
            with open(path,'w',encoding='ascii') as f:
                f.write(c['pem'])
            c['ca']=path
        if not c.get('ca'):
            c.pop('ca',None)
        with pg.connect(c) as db:
            try:
                yield db
            finally:
                db.rollback()


def diagnose(cfg):
    steps=[]
    stage='dbHost'
    try:
        if not re.fullmatch(r'[A-Za-z0-9.-]+',cfg['host']) or not 1<=int(cfg['port'])<=65535:
            raise ValueError()
        infos=socket.getaddrinfo(cfg['host'],int(cfg['port']),socket.AF_INET,socket.SOCK_STREAM)
        ips=[i[4][0] for i in infos]
        if not ips or not all(any(ipaddress.ip_address(ip) in ipaddress.ip_network(net)
                                  for net in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','127.0.0.0/8')) for ip in ips):
            raise ValueError()
        stage='dbNetwork'
        with socket.create_connection((ips[0],int(cfg['port'])),timeout=4):
            steps.append(stage)
        stage='dbLogin'
        with connection(dict(cfg,hostaddr=ips[0])) as db:
            steps.append(stage)
            stage='dbRole'
            role=db.execute("SELECT rolsuper,rolcreatedb,rolcreaterole FROM pg_catalog.pg_roles WHERE rolname=current_user").fetchone()
            if not role or any(role):
                raise ValueError()
            steps.append(stage)
            stage='dbSchema'
            if not db.execute("SELECT has_schema_privilege(current_user,'james_core','USAGE')").fetchone()[0]:
                raise ValueError()
            tables={r[0] for r in db.execute("SELECT tablename FROM pg_catalog.pg_tables WHERE schemaname='james_core'")}
            if tables:
                if not set(REQUIRED)<=tables:
                    raise ValueError()
                for table,columns in REQUIRED.items():
                    db.execute('SELECT '+','.join(columns.split())+' FROM james_core.'+table+' LIMIT 0')
                steps.append('dbExisting')
            else:
                steps.append('dbEmpty')
            stage='dbWrite'
            if tables:
                for table in REQUIRED:
                    for perm in ('SELECT','INSERT','UPDATE','DELETE'):
                        if not db.execute("SELECT has_table_privilege(current_user,%s,%s)",('james_core.'+table,perm)).fetchone()[0]:
                            raise PermissionError()
            table='james_core.jc_check_'+secrets.token_hex(10)
            db.execute('CREATE TABLE '+table+' (v INTEGER)')
            db.execute('INSERT INTO '+table+' VALUES (1)')
            db.execute('UPDATE '+table+' SET v=2')
            if db.execute('DELETE FROM '+table+' RETURNING v').fetchone()!=(2,):
                raise ValueError()
        steps.append(stage)
        return dict(ok=True,steps=steps)
    except Exception as exc:
        # Never pass driver exception details to the browser.
        if stage=='dbLogin' and ('certificate' in str(exc).lower() or isinstance(exc,ssl.SSLError)):
            stage='dbTLS'
        return dict(ok=False,steps=steps,problem=stage)


def local(path):
    steps=[]
    stage='dbFile'
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=rw',uri=True,timeout=3)) as db:
            if db.execute('PRAGMA quick_check').fetchone()!=('ok',):
                raise ValueError()
            steps.append(stage)
            stage='dbSchema'
            for table,columns in REQUIRED.items():
                db.execute('SELECT '+','.join(columns.split())+' FROM '+table+' LIMIT 0')
            steps.append('dbExisting')
            stage='dbLocalWrite'
            db.execute('BEGIN IMMEDIATE')
            db.execute('UPDATE preferences SET body=body WHERE 0')
            db.rollback()
            steps.append(stage)
        return dict(ok=True,steps=steps)
    except sqlite3.Error:
        return dict(ok=False,steps=steps,problem=stage)
    except ValueError:
        return dict(ok=False,steps=steps,problem=stage)


class Profiles:
    def __init__(self,root,active):
        self.path=root/'database-profiles.json'
        self.active=active
        self.saved=json.loads(self.path.read_text()) if self.path.exists() else {}
        self.lock=threading.Lock()
        self.pending={}

    def view(self):
        def summary(key,c):
            return dict(id=key,**{k:c.get(k,'') for k in (*FIELDS,'name','purpose','revision')},
                        customCA=bool(c.get('ca') or c.get('pem')))
        return dict(active=summary('active',self.active or {}),profiles=[summary(k,c) for k,c in self.saved.items()])

    def manage(self,d,uid):
        op=d['action']
        key=d.get('id','')
        with self.lock:
            if op=='view':
                return self.view()
            if key=='active':
                if op!='check':
                    raise PermissionError()
                cfg=self.active
            else:
                if key and key not in self.saved:
                    raise PermissionError()
                old=self.saved.get(key,{})
                if old.get('revision','')!=d.get('revision',''):
                    raise PermissionError()
                if op in ('save','remove'):
                    updated=self.saved.copy()
                    if op=='remove':
                        if not key:
                            raise PermissionError()
                        del updated[key]
                    else:
                        target,ticket,expiry,cfg=self.pending.pop(uid)
                        if target!=key or d.get('ticket')!=ticket or time.monotonic()>expiry:
                            raise PermissionError()
                        updated[key or secrets.token_hex(12)]=dict(cfg,revision=secrets.token_hex(16))
                    temp=self.path.with_suffix('.tmp')
                    with os.fdopen(os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600),'w') as f:
                        json.dump(updated,f)
                    temp.replace(self.path)
                    self.saved=updated
                    self.pending.clear()
                    return self.view()
                if op=='probe':
                    self.pending.pop(uid,None)
                    cfg={k:str(d.get(k,'')).strip() for k in (*FIELDS,'name','purpose','pem')}
                    if not all(cfg[k] for k in (*FIELDS,'name')):
                        raise ValueError()
                    same=all(cfg[k]==old.get(k) for k in FIELDS)
                    if same and not cfg['pem'] and not d.get('clearCA'):
                        cfg['pem']=old.get('pem','')
                    cfg['password']=d.get('password') or (old.get('password') if same and cfg['pem']==old.get('pem') else '')
                    if not cfg['password']:
                        raise ValueError()
                elif op=='check' and key:
                    cfg=old
                else:
                    raise PermissionError()
        result=diagnose(cfg) if cfg else local(self.path.parent/'local.sqlite')
        if op=='probe' and result['ok']:
            with self.lock:
                if self.saved.get(key) is not (old or None):
                    raise PermissionError()
                result['ticket']=secrets.token_hex(16)
                self.pending[uid]=key,result['ticket'],time.monotonic()+600,cfg
        return result
