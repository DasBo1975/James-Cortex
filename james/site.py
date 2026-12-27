"""Trusted installation bindings, never writable via the chat or browser form."""
from importlib.util import find_spec

if find_spec(__package__+'.site_private'):
    from .site_private import VALUES
else:
    VALUES={}

ACCOUNT=VALUES.get('account','')
OWNER=VALUES.get('owner','')
