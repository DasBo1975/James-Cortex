"""One pinned private channel. Never downgrade a protected request."""
from .site import VALUES
import http.client
import ipaddress
import os
from pathlib import Path
import socket
import subprocess
from urllib.parse import urlsplit


MODEL_HOST = os.environ.get('JAMES_MODEL_LINK_HOST') or VALUES.get('model')
LINK = 'ssh+http://'+str(ipaddress.IPv4Address(MODEL_HOST))+':9931' if MODEL_HOST else None
TARGET = LINK+'/v1/chat/completions' if LINK else None


class ModelLink(http.client.HTTPConnection):
    """Use the existing sshd, with a pinned host and a forced stream to the router."""

    def __init__(self):
        super().__init__(MODEL_HOST,9931,timeout=8)
        self.child = None

    def stop_channel(self):
        if self.child is not None:
            if self.child.poll() is None:
                self.child.terminate()
            try:
                self.child.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.child.kill()
                self.child.wait()
            self.child = None

    def connect(self):
        self.stop_channel()
        creds = Path(os.environ.get('CREDENTIALS_DIRECTORY','/nonexistent'))
        identity, hosts = creds/'model-id', creds/'model-hosts'
        if not (identity.is_file() and hosts.is_file()):
            raise OSError('Model channel not configured')
        args = ['/usr/bin/ssh','-4','-T','-a','-x','-F','/dev/null','-i',str(identity),
                '-oBatchMode=yes','-oIdentitiesOnly=yes','-oIdentityAgent=none',
                '-oStrictHostKeyChecking=yes','-oGlobalKnownHostsFile=/dev/null',
                '-oUserKnownHostsFile='+str(hosts),'-oHostKeyAlgorithms=ssh-ed25519',
                '-oPreferredAuthentications=publickey','-oClearAllForwardings=yes',
                '-oConnectTimeout=5','-oConnectionAttempts=1','-oLogLevel=ERROR',
                'james-model-link@'+MODEL_HOST,'model']
        local, peer = socket.socketpair()
        try:
            self.child = subprocess.Popen(args,stdin=peer,stdout=peer,stderr=subprocess.DEVNULL,
                                          env={'PATH':'/usr/bin:/bin'},close_fds=True)
            local.settimeout(self.timeout)
            self.sock = local
        except BaseException:
            local.close()
            self.stop_channel()
            raise
        finally:
            peer.close()


class LocalTarget:
    """Standalone only. Validate each DNS answer and connect to that IP, keeping TLS SNI."""
    def __init__(self,address,api='openai',no_load=False):
        if urlsplit(address).scheme not in ('http','https'):
            if not LINK or address!=LINK or api!='openai':
                raise ValueError('Unconfigured model link')
        self.api=api
        self.no_load=no_load
        self.url=urlsplit(address+('/api/chat' if api=='ollama' else '/v1/chat/completions'))

    def connect(self,timeout=8,context=None):
        u=self.url
        if u.scheme=='ssh+http':
            if not TARGET or u.geturl()!=TARGET:
                raise ValueError('Model link mismatch')
            conn=ModelLink()
            conn.timeout=timeout
            return conn
        if u.scheme not in ('http','https'):
            raise ValueError('Unsupported scheme')
        ips=[r[4][0] for r in socket.getaddrinfo(u.hostname,u.port,socket.AF_INET,socket.SOCK_STREAM)]
        if u.hostname=='localhost' and not all(ipaddress.ip_address(i).is_loopback for i in ips):
            raise PermissionError('invalid loopback')
        local=('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','127.0.0.0/8')
        if not ips or not all(any(ipaddress.ip_address(i) in ipaddress.ip_network(n) for n in local) for i in ips):
            raise PermissionError('local endpoints only')
        cls=http.client.HTTPSConnection if u.scheme=='https' else http.client.HTTPConnection
        conn=cls(u.hostname,u.port,timeout=timeout,**(dict(context=context) if context else {}))
        conn._create_connection=lambda addr,*args,**kw:socket.create_connection((ips[0],u.port),*args,**kw)
        return conn


def open_model(url):
    if isinstance(url,LocalTarget):
        return url.url,url.connect()
    u = urlsplit(url)
    if TARGET and url == TARGET:
        return u, ModelLink()
    if u.username is not None or u.query or u.fragment or not u.hostname:
        raise ValueError('endpoint')
    if u.scheme == 'https':
        return u, http.client.HTTPSConnection(u.hostname,u.port,timeout=8)
    if u.scheme == 'http' and u.hostname in ('127.0.0.1','::1'):
        return u, http.client.HTTPConnection(u.hostname,u.port,timeout=8)
    raise ValueError('Unprotected model endpoint')


def release(conn):
    # HTTPConnection.close can also run before a close-delimited body is consumed.
    # Reap the SSH client only after the caller has finished reading that body.
    conn.close()
    if isinstance(conn, ModelLink):
        conn.stop_channel()
