"""ioBroker standalone WS, integrated Pure WS and Socket.IO over WebSocket. Only typed operations reach this transport."""
import http.client
import json
import queue
import secrets
import threading
import time
from urllib.parse import urlencode

from .direct import Simple, checked_id, AuthenticationFailed, WriteDenied, Denied, Unclear, reading


class Web(Simple):
    transport='WebSocket'

    def __init__(self,protocol="ws",**cfg):
        self.protocol=protocol
        super().__init__(**cfg)
        if self.auth and not self.tls:
            raise AuthenticationFailed()
        self.user,self.password=cfg['user'],cfg['password']
        self.lock=threading.RLock()
        self.socket=None
        self.seq=0
        self.watching=set()
        self.changes=0
        self.reconnects=0
        self.last_change=0
        self.closed=threading.Event()
        self.monitor=None

    def _login(self):
        if not self.auth:
            return {}
        conn=http.client.HTTPSConnection(self.host,self.port,timeout=4,context=self.tls)
        try:
            if self.protocol=='standalone':
                form=urlencode(dict(username=self.user,password=self.password,client_id='ioBroker',grant_type='password'))
                conn.request('POST','/oauth/token',form,{'Content-Type':'application/x-www-form-urlencoded'})
                r=conn.getresponse()
                if r.status!=200:
                    raise AuthenticationFailed()
                token=json.load(r).get('access_token')
                if not token or not isinstance(token,str) or not token.isprintable():
                    raise AuthenticationFailed()
                return {'Cookie':'access_token='+token}
            form=urlencode(dict(username=self.user,password=self.password,origin='/'))
            conn.request('POST','/login',form,{'Content-Type':'application/x-www-form-urlencoded'})
            r=conn.getresponse()
            cookies=[v.split(';')[0] for k,v in r.getheaders()
                     if k.lower()=='set-cookie' and v.startswith('connect.sid=')]
            if r.status not in (200,302,303) or not cookies or 'login' in r.getheader('Location',''):
                raise AuthenticationFailed()
            return {'Cookie':cookies[0]}
        finally:
            conn.close()

    def _listen(self,socket,replies):
        try:
            for msg in socket:
                if self.protocol=='socketio':
                    if msg.startswith('2'):
                        socket.send('3'+msg[1:])
                    elif msg.startswith('43'):
                        key,sep,body=msg[2:].partition('[')
                        if sep and key.isdigit():
                            replies.put((int(key),json.loads('['+body)))
                    elif msg.startswith('42'):
                        event=json.loads(msg[2:])
                        if event[0]=='reauthenticate':
                            replies.put(('auth',None))
                            break
                        if event[0]=='stateChange' and socket is self.socket and event[1] in self.watching:
                            self.changes+=1
                            self.last_change=time.time_ns()//1000000
                    elif msg.startswith(('41','44','1')):
                        break
                    continue
                a=json.loads(msg)
                if a[0]==1:
                    socket.send('[2]')
                elif a[0]==3:
                    replies.put((a[1],a[-1]))
                elif a[0]==0 and a[2]=='___ready___':
                    replies.put(('ready',None))
                elif a[0]==0 and a[2]=='reauthenticate':
                    replies.put(('auth',None))
                    break
                elif a[0]==0 and a[2]=='stateChange' and socket is self.socket and a[3][0] in self.watching:
                    self.changes+=1
                    self.last_change=time.time_ns()//1000000
        except Exception:
            pass
        finally:
            replies.put((None,None))
            socket.close()

    def _drop(self):
        sock,self.socket=self.socket,None
        if sock:
            sock.close()

    def close(self):
        self.closed.set()
        with self.lock:
            self._drop()

    def _open(self):
        if self.closed.is_set():
            raise ConnectionError()
        if self.socket and self.listener.is_alive():
            return
        from websockets.sync.client import connect
        url=('wss' if self.tls else 'ws')+f'://{self.host}:{self.port}/?sid='+secrets.token_hex(10)
        if self.protocol=='socketio':
            url=url.split('?')[0]+'socket.io/?EIO=4&transport=websocket&ws=true'
        self.socket=connect(url,ssl=self.tls,proxy=None,open_timeout=10,close_timeout=1,
                            additional_headers=self._login(),max_size=None)
        self.replies=queue.Queue()
        if self.protocol=='socketio':
            if not self.socket.recv(timeout=4).startswith('0'):
                raise ConnectionError()
            self.socket.send('40')
            if not self.socket.recv(timeout=4).startswith('40'):
                raise AuthenticationFailed()
            self.replies.put(('ready',None))
        self.listener=threading.Thread(target=self._listen,args=(self.socket,self.replies),daemon=True)
        self.listener.start()
        if self.replies.get(timeout=5)[0]!='ready':
            raise AuthenticationFailed()
        auth=self._exchange('authenticate')
        if not auth or auth[0] is not True:
            raise AuthenticationFailed()
        if self.auth and auth[1] is not True:
            raise Denied('Anonymer Zugriff möglich')
        who=self._value('getUserPermissions').get('user','')
        if self.auth and who!='system.user.'+self.user:
            raise AuthenticationFailed()
        if not who or (not self.auth and auth[1] is True):
            raise AuthenticationFailed()
        if who=='system.user.admin' and not self.allow_admin:
            raise Denied('adminConsent')
        for name in self.watching:
            self._value('subscribe',name)

    def _exchange(self,method,*args):
        self.seq+=1
        if self.protocol=='socketio':
            self.socket.send('42'+str(self.seq)+json.dumps([method,*args]))
        else:
            self.socket.send(json.dumps([3,self.seq,method,args]))
        key,reply=self.replies.get(timeout=5)
        if key=='auth':
            raise AuthenticationFailed()
        if key!=self.seq:
            raise ConnectionError()
        return reply

    def _value(self,method,*args):
        answer=self._exchange(method,*args)
        if not answer or answer[0]:
            if method=='setState':
                raise WriteDenied()
            raise Denied()
        return answer[1] if len(answer)>1 else None

    def call(self,method,*args):
        with self.lock:
            try:
                self._open()
                return self._value(method,*args)
            except (Denied,AuthenticationFailed):
                self._drop()
                raise
            except OSError:
                self._drop()
                raise
            except Exception:
                self._drop()
                raise ConnectionError() from None

    def categories(self):
        response=self.call('getObjectView','system','enum',{'startkey':'enum.','endkey':'enum.\u9999'})
        return sorted(r['id'] for r in response['rows'] if r['id'].startswith('enum.') and r['value']['type']=='enum')

    def object(self,name):
        obj=self.call('getObject',checked_id(name))
        if not obj or obj.get('_id')!=name or obj['type']!=('enum' if name==self.category else 'state'):
            raise Unclear()
        self.clock.source_ms=time.time_ns()//1000000
        return obj

    def state(self,name):
        row=self.call('getState',checked_id(name))
        if not row:
            raise Unclear()
        return reading(name,row)

    def write(self,target,value):
        if self.call('setState',checked_id(target),dict(val=value,ack=False))!=target:
            raise Unclear()

    def post_status(self,path,body):
        self.write(checked_id(path)+'.inbox',body)

    def watch(self,points):
        with self.lock:
            targets=set(points)
            for name in self.watching-targets:
                self.call('unsubscribe',name)
                self.watching.remove(name)
            for name in targets-self.watching:
                self.call('subscribe',checked_id(name))
                self.watching.add(name)
            if not self.monitor:
                self.monitor=threading.Thread(target=self._recover,daemon=True)
                self.monitor.start()

    def _recover(self):
        delay=1
        while not self.closed.wait(delay):
            with self.lock:
                if self.socket and self.listener.is_alive():
                    continue
                try:
                    self._open()
                    self.reconnects+=1
                    delay=1
                except (AuthenticationFailed,Denied):
                    self._drop()
                    return
                except Exception:
                    self._drop()
                    delay=min(delay*2,60)

    def snapshot(self):
        points=super().snapshot()
        if self.monitor and set(points)!=self.watching:
            self.watch(points)
        return points
