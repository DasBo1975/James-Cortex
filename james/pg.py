"""PostgreSQL storage for the single operator release. One dedicated schema."""
from contextlib import contextmanager
import re
from .store import Store


def connect(cfg):
    import psycopg
    if not re.fullmatch(r'[a-zA-Z0-9.-]+', cfg['host']) or not re.fullmatch(r'[\w.-]+',cfg['database']) or not cfg['password']:
        raise ValueError()
    return psycopg.connect(host=cfg['host'], hostaddr=cfg.get('hostaddr'), port=int(cfg['port']), dbname=cfg['database'],
        user=cfg['user'], password=cfg['password'], connect_timeout=5,
        sslmode='verify-full', sslrootcert=cfg.get('ca') or '/etc/ssl/certs/ca-certificates.crt',
        options='-c search_path=james_core,pg_catalog -c statement_timeout=6000 -c lock_timeout=3000')


def check(cfg):
    with connect(cfg) as c:
        role=c.execute("SELECT rolsuper,rolcreatedb,rolcreaterole FROM pg_roles WHERE rolname=current_user").fetchone()
        if not role or any(role):
            raise PermissionError()
        if c.execute("SELECT EXISTS (SELECT FROM pg_tables WHERE schemaname='james_core')").fetchone()[0]:
            raise PermissionError()
        if not c.execute("SELECT has_schema_privilege(current_user,'james_core','USAGE') AND has_schema_privilege(current_user,'james_core','CREATE')").fetchone()[0]:
            raise PermissionError()
        c.execute('CREATE TABLE james_core.install_check (v INTEGER)')
        c.execute('INSERT INTO james_core.install_check VALUES (1)')
        if c.execute('SELECT v FROM james_core.install_check').fetchone()!=(1,):
            raise ValueError()
        c.rollback()


class Row(dict):
    def __getitem__(self,k):
        return list(self.values())[k] if isinstance(k,int) else super().__getitem__(k)
    def __iter__(self):
        return iter(self.values())


def factory(cursor):
    names=[d.name for d in cursor.description] if cursor.description else []
    return lambda values:Row(zip(names,values))


class Session:
    def __init__(self,c):
        self.c=c
    def executescript(self,script):
        for sql in script.split(';'):
            if sql.strip():
                self.execute(sql)
    def execute(self,sql,args=()):
        if sql=='BEGIN IMMEDIATE':
            return self.c.execute('LOCK TABLE selection IN SHARE ROW EXCLUSIVE MODE')
        sql=sql.replace('seq INTEGER PRIMARY KEY','seq BIGSERIAL PRIMARY KEY').replace('updated INTEGER','updated BIGINT')
        sql=sql.replace('started INTEGER','started BIGINT')
        sql=sql.replace('chat IS ?', 'chat IS NOT DISTINCT FROM ?')
        sql=sql.replace("json_extract(stats,'$.voice.source')","(stats::jsonb #>> '{voice,source}')")
        sql=re.sub(r"json_type\(stats,'\$\.(\w+)'\)",r"jsonb_typeof(stats::jsonb -> '\1')",sql)
        sql=re.sub(r"json_extract\(stats,'\$\.(total_ms|rounds)'\)",r"(stats::jsonb ->> '\1')::bigint",sql)
        sql=re.sub(r"json_extract\(stats,'\$\.(\w+)'\)",r"(stats::jsonb ->> '\1')",sql)
        if sql.startswith('INSERT OR IGNORE'):
            sql=sql.replace('INSERT OR IGNORE','INSERT')+' ON CONFLICT DO NOTHING'
        return self.c.execute(sql.replace('?','%s'),args or None)


class PgStore(Store):
    def __init__(self,path,cfg):
        self.cfg=cfg
        super().__init__(path)

    @contextmanager
    def db(self):
        with connect(self.cfg) as c:
            c.row_factory=factory
            yield Session(c)

    def verify(self,steps):
        with connect(self.cfg) as c:
            c.execute('SELECT id,title,model,updated FROM chats LIMIT 0')
            c.execute('SELECT id,chat,question,answer,stats FROM turns LIMIT 0')
            c.execute('SELECT body FROM preferences LIMIT 0')
        steps.append('PostgreSQL · TLS · SELECT')
        return 'ready'
