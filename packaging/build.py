"""Build from a reviewed, allowlisted clean export, never a developer checkout."""
import hashlib, json, os, re, subprocess, sys, tempfile
from pathlib import Path
from shutil import copyfile
out=Path(sys.argv[1]).resolve()
out.mkdir(exist_ok=True)
version=re.search(r'^VERSION = "([0-9]+\.[0-9]+\.[0-9]+(?:-beta[1-9][0-9]*)?)"$',Path('james/__init__.py').read_text(),re.M)[1]
debian=version.replace('-beta','~beta')
tag='v'+version
asset='james-cortex_'+version+'_all.deb'
url='https://github.com/DasBo1975/James-Cortex/releases/download/'+tag+'/'
epoch='1704067200'
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
files=sorted([p for p in Path("james").rglob("*") if p.is_file()]+list(map(Path,['james-core.service','manage.sh','install.sh'])))
if Path('.git').exists() or any(p.is_symlink() or p.name=='site_private.py' or '__pycache__' in p.parts or not re.fullmatch('[a-zA-Z0-9_./-]+',str(p)) for p in files):
    sys.exit('Use a clean release export')
with tempfile.TemporaryDirectory() as work:
    root=Path(work)
    payload=root/'usr/share/james-cortex'
    for f in files:
        (payload/f).parent.mkdir(exist_ok=True,parents=True)
        copyfile(f,payload/f)
    manifest=''.join(digest(f)+'  '+str(f)+'\n' for f in files)
    (payload/'PAYLOAD.sha256').write_text(manifest)
    doc=root/'usr/share/doc/james-cortex'
    doc.mkdir(parents=True)
    for name in ['LICENSE','LEGAL.md','THIRD_PARTY_NOTICES.md','PRIVACY.md','DISCLAIMER.md','SECURITY.md']:
        copyfile(name,doc/('copyright' if name=='LICENSE' else name))
    (root/'DEBIAN').mkdir()
    (root/'DEBIAN/control').write_text(f"""Package: james-cortex
Version: {debian}
Architecture: all
Maintainer: DasBo1975 <dasbo1975@outlook.de>
Depends: python3 (>= 3.13), python3-psycopg (>= 3), python3-websockets (>= 15), ca-certificates, curl, openssl, util-linux, passwd, coreutils, tar, gzip, hostname, systemd-sysv
Description: James Cortex installer payload for Debian 13
 Local assistant with optional integration services.
""")
    for p in [root,*root.rglob('*')]:
        p.chmod(0o755 if p.is_dir() else 0o644)
        os.utime(p,(int(epoch),int(epoch)))
    subprocess.run(['dpkg-deb','--root-owner-group','--threads-max=1','-Zxz','--build',work,str(out/asset)],env=dict(os.environ,SOURCE_DATE_EPOCH=epoch),check=True)
    (out/'release.json').write_text(json.dumps(dict(product='James Cortex',version=version,tag=tag,package=asset,sha256=digest(out/asset),build=digest(payload/'PAYLOAD.sha256')[:40]),sort_keys=True)+'\n')
    cmd=f"""(set -eu; test "$(id -u)" = 0; . /etc/os-release; test "$ID-$VERSION_ID" = debian-13; test -d /run/systemd/system; d=$(mktemp -d); trap 'rm -f "$d/james.deb"; rmdir "$d"' EXIT; export DEBIAN_FRONTEND=noninteractive; apt-get update; apt-get install -y --no-install-recommends ca-certificates curl; curl -fsSL --proto '=https' --proto-redir '=https' '{url}{asset}' -o "$d/james.deb"; echo '{digest(out/asset)}  '"$d/james.deb" | sha256sum -c -; chmod 755 "$d"; apt-get install --no-remove -y --no-install-recommends "$d/james.deb"; test "$(dpkg-query -W -f='\u0024{{Version}}' james-cortex)" = '{debian}'; cd /usr/share/james-cortex; echo '{digest(payload/'PAYLOAD.sha256')}  PAYLOAD.sha256' | sha256sum -c -; sha256sum --quiet -c PAYLOAD.sha256; bash install.sh)"""
    (out/'INSTALL.txt').write_text(cmd+'\n')
    # Keep both language editions in lockstep with the verified installer.
    start, end = '<!-- install:start -->', '<!-- install:end -->'
    block = start + '\n```bash\n' + cmd + '\n```\n' + end
    for readme in ('README.md', 'README.en.md'):
        path = Path(readme)
        text = path.read_text(encoding='utf-8')
        if text.count(start) != 1 or text.count(end) != 1 or text.index(start) >= text.index(end):
            sys.exit('Invalid install markers in ' + readme)
        expected = text[:text.index(start)] + block + text[text.index(end)+len(end):]
        if expected != text:
            if sys.argv[2:] != ['--sync-readmes']:
                sys.exit('Installer mismatch in ' + readme + '. Regenerate both in a writable clean export with --sync-readmes and review.')
            path.write_text(expected,encoding='utf-8',newline='\n')
(out/'SHA256SUMS').write_text(''.join(digest(out/f)+'  '+f+'\n' for f in [asset,'INSTALL.txt','release.json']))
