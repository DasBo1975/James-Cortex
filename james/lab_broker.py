"""Opt-in loopback lab. Credentials and allowed synthetic point pairs stay server-side."""
import threading
import ssl
from .direct import Simple, Denied, AuthenticationFailed
from .selection import Selection
from .i18n import strings


class LabBroker:
    def __init__(self, core, config, password):
        self.core, self.config, self.password = core, config, password
        self.lock = threading.Lock()
        self.pending = None
        self.labels = strings(core.settings.general.get("language","de"))["broker"]
        self.preview = None

    def run(self, data):
        with self.lock:
            try:
                return self.connect(data)
            except ssl.SSLError:
                return dict(message=self.labels['tls'])
            except AuthenticationFailed:
                return dict(message=self.labels['auth'])
            except Denied:
                return dict(message=self.labels['denied'])
            except OSError:
                return dict(message=self.labels['network'])
            except Exception:
                return dict(message=self.labels['format'])

    def connect(self, data):
        cfg = self.config
        category = data.get('category')
        if category and category not in cfg['categories']:
            raise Denied()
        if not category:
            self.pending = None
            self.preview = None
        if data.get('address') and data['address'].rstrip('/') != f"https://{cfg['host']}:{cfg['port']}":
            return dict(message=self.labels['mismatch'])
        if data.get('user') and data['user'] != cfg['user']:
            return dict(message=self.labels['account'])
        password = self.pending if category else data.get('password')
        api = Simple(cfg['host'], cfg['port'], cfg['user'], password or self.password,
                     category or next(iter(cfg['categories'])), cfg.get('ca'))
        visible = [c for c in api.categories() if c in cfg['categories']]
        if not category:
            if data.get('expected') and data['expected'] not in visible:
                return dict(categories=[],message=self.labels['missing'])
            self.pending = password
            return dict(categories=visible, message=self.labels['select']
                        if visible else self.labels['none'])
        if category not in visible:
            return dict(message=self.labels['missing'])
        if self.core.direct and self.core.direct.api.category != category:
            return dict(message=self.labels['restart'])
        selection = Selection(self.core.store, api)
        revision, _ = selection.current()
        rows = {p['key']:dict(point=p) for p in api.snapshot().values()}
        allowed = cfg['categories'][category]
        points = []
        for row in rows.values():
            p = row['point']
            rule = allowed.get(p['id'])
            if cfg.get('dynamic'):
                switch=p['type']=='boolean' and p['role'] in ('switch','switch.light')
                dim=p['type']=='number' and p['role'] in ('level.dimmer','level.brightness') and p['min']==0 and p['max']==100 and p['unit']=='%'
                rule=dict(target=p['target'],name=p['id'].split('.')[-1],room='',function=p['role'],
                          device=p['id'],write=switch,dim=dim)
            if not rule or rule['target'] != p['target']:
                raise Denied()
            if api.state(p['id'])['ack'] is not True:
                return dict(message=self.labels['ack'])
            edit = data.get('mapping',{}).get(p['id'],{})
            name,room = (edit.get(k,rule[k]).strip() for k in ('name','room'))
            if not data.get('preview') and (not name or not room):
                return dict(message=self.labels['required'])
            if cfg.get('dynamic'):
                rule['device']=str((room.casefold(),name.casefold()))
            row['grant'] = dict(name=name, room=room, aliases=rule.get('aliases', []),
                                function=rule['function'], device=rule['device'], read=True,
                                write=rule.get('write') is True and edit.get('enable',False) is True,
                                dim=rule.get('dim') is True and edit.get('enable',False) is True)
            points.append(dict(id=p['id'],target=p['target'],role=p['role'],name=name,room=room,
                               writable=p['writable'] and bool(rule.get('write') or rule.get('dim'))))
        if data.get('preview'):
            self.preview = (category, revision, set(rows))
            return dict(points=points, message=self.labels['review']
                        if points else self.labels['empty'])
        if self.preview != (category, revision, set(rows)) or set(data.get('mapping',{}))!={p['id'] for p in points}:
            return dict(message=self.labels['changed'])
        self.preview = None
        selection._save(revision, rows)
        self.core.direct = selection
        self.core.settings.broker(api)
        self.core.settings.check('io')
        return dict(points=points, settings=self.core.settings.view(),
                    message=self.labels['mapped'].format(count=len(points)))
