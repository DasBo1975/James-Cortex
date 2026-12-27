"""Isolated operator lab. Loopback only. Refuses existing non-lab directories."""
from pathlib import Path
import os
import secrets
import sys
from .server import serve
from .store import Store
from .core import Core


def local(directory):
    root=Path(directory)
    marker=root/'.james-lab'
    if not root.exists():
        root.mkdir(mode=0o700)
        marker.touch(mode=0o600)
    if not marker.is_file() or root.is_symlink():
        raise ValueError('Eigenes leeres Testverzeichnis erforderlich')
    core=Core(Store(str(root/'local.sqlite')),dict(models=[],timezone='UTC'),'')
    httpd=serve(core,0)
    httpd.lab_token=secrets.token_hex(32)
    if os.getenv('JAMES_LAB_PROFILE'):
        import json
        from .lab_broker import LabBroker
        profile=json.loads(Path(os.environ['JAMES_LAB_PROFILE']).read_text(encoding='utf-8-sig'))
        httpd.lab_broker=LabBroker(core,profile,Path(profile['password_file']).read_text().strip())
    return httpd


if __name__=='__main__':
    os.umask(0o077)
    with local(sys.argv[1]) as httpd:
        url=f'http://127.0.0.1:{httpd.server_port}/#session={httpd.lab_token}'
        if '--browser' in sys.argv[2:]:
            import webbrowser
            print('JAMES CORTEX | Lokale Vorschau. Zum Beenden Strg+C.')
            webbrowser.open(url)
        else:
            print(url,flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
