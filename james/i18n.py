"""Shared interface vocabulary. No dependency on speech or model configuration."""
import json
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=2)
def strings(language='de'):
    if language not in ('de', 'en'):
        language = 'de'
    return json.loads((Path(__file__).with_name('locales') / (language+'.json')).read_text(encoding='utf-8'))
