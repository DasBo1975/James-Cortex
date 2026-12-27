"""One operator, one versioned set of Markdown files for all Core adapters."""
import hashlib
import os
import re
import tempfile
import threading
from pathlib import Path

FILES = ('IDENTITY.md', 'SOUL.md', 'AGENTS.md', 'USER.md', 'ENVIRONMENT.md')
DEFAULTS = Path(__file__).with_name('defaults')
MAX_BYTES = 128 * 1024  # HTTP transport ceiling, not a model token budget


class Conflict(Exception):
    pass


class ProfileError(Exception):
    pass


def validate(files):
    if not isinstance(files, dict) or set(files) != set(FILES):
        raise ValueError('files')
    for s in files.values():
        if (not isinstance(s, str) or not s.strip() or '<|' in s
                or re.search(r'[\x00-\x08\x0b-\x1f\x7f]', s)):
            raise ValueError('text')
    if sum(len(s.encode()) for s in files.values()) > MAX_BYTES:
        raise ValueError('size')


def read_files(folder):
    try:
        files = {name: (folder/name).read_bytes().decode('utf8') for name in FILES}
        validate(files)
        return files
    except (OSError, ValueError) as exc:
        raise ProfileError() from exc


class Profile:
    """Publish a complete folder in one rename. Only the authenticated UI writes."""
    def __init__(self, path):
        self.scope = 'Die fünf Profildateien bilden den Systemtext. Für die Eingabe gilt das Kontextfenster abzüglich der gewählten Antwortlänge.'
        self.path = Path(path)
        self.lock = threading.Lock()
        if not self.path.exists():
            self.path.mkdir(mode=0o700)
            self._publish(1, read_files(DEFAULTS))

    def _versions(self):
        versions = sorted((int(p.name) for p in self.path.iterdir()
                           if re.fullmatch('[1-9][0-9]*', p.name)), reverse=True)
        if not versions:
            raise ProfileError()
        return versions

    def _publish(self, number, files):
        with tempfile.TemporaryDirectory(dir=self.path) as stage:
            folder = Path(stage)/'profile'
            folder.mkdir(mode=0o700)
            for name in FILES:
                with (folder/name).open('xb') as f:
                    f.write(files[name].encode())
                    f.flush()
                    os.fsync(f.fileno())
            if read_files(folder) != files:
                raise ProfileError()
            folder.rename(self.path/str(number))

    def view(self, version=None):
        with self.lock:
            versions = self._versions()
            current = versions[0]
            if version is None:
                version = current
            if type(version) is not int or version not in versions:
                raise ValueError('unknown revision')
            return dict(current=current, version=version, versions=versions,
                        files=read_files(self.path/str(version)), maximum=MAX_BYTES, scope=self.scope)

    def save(self, data):
        if set(data) != {'base','files'} or type(data['base']) is not int:
            raise ValueError('revision')
        files = data['files']
        validate(files)
        with self.lock:
            current = self._versions()[0]
            if current != data['base']:
                raise Conflict()
            if files != read_files(self.path/str(current)):
                self._publish(current+1, files)
                current += 1
            if read_files(self.path/str(current)) != files:
                raise ProfileError()
            return dict(current=current)

    def prompt(self, model, name='James'):
        snapshot = self.view()
        parts = [snapshot['files'][name].strip() for name in FILES]
        if name!='James' and parts[0]==(DEFAULTS/'IDENTITY.md').read_text('utf8').strip():
            parts[0]=parts[0].replace('James',name,1)
            validate(dict(zip(FILES,parts)))
        system = '\n'.join(parts)
        return system, snapshot['version'], hashlib.sha256(system.encode()).hexdigest()
