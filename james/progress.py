"""Transient feedback. No chat messages, model calls or storage of user content."""
import base64
import secrets
import threading
import time
from .i18n import strings
from . import speech

THINK=('Lass mich kurz überlegen.', 'Ich denke kurz darüber nach.')
CHECK=('Ich sehe mal nach.', 'Einen Moment, ich prüfe das.')
WAIT=('Einen Moment bitte.', 'Einen kleinen Augenblick.')
_clips={}
_generation=0


def warm(store,preset=None,renderer=None):
    """Prepare only fixed neutral clips. A profile change invalidates prior audio."""
    global _generation
    _generation+=1
    generation=_generation
    _clips.clear()
    def prepare():
        try:
            profile=preset or speech.saved(store)
            if not profile:
                return
            render=renderer or (speech.synthesize if profile['engine']=='supertonic' else speech.piper.render)
            for phrase in WAIT+THINK+CHECK:
                if generation!=_generation:
                    return
                wav=render(profile,phrase)
                if generation==_generation:
                    _clips[phrase]=(profile,base64.b64encode(wav).decode())
        except Exception:
            # Cache misses must not block or replace the actual answer.
            return
    threading.Thread(target=prepare,name='speech-hints',daemon=True).start()


def current(core, ident, mac=None, browser=False):
    """At most one neutral update per active request, bound to the same channel."""
    with core.lock:
        job=core.job
        if not job or job.id!=ident or job.source!=mac or job.cancelled.is_set() or not job.stage or job.notified:
            return {}
        job.notified=True
        options={'model':THINK,'research':CHECK}.get(job.stage,WAIT)
        if mac is None or browser:
            labels=strings(core.settings.general.get('language','de'))['ui']
            text=labels[{'model':'progressThink','research':'progressCheck'}.get(job.stage,'progressWait')]
            job.feedback=dict(text=text,stage=job.stage,ms=round((time.monotonic()-job.started)*1000))
            return dict(text=text)
    profile=core.bridge_profile() if hasattr(core,'bridge_profile') else speech.saved(core.store)
    matches=[(phrase,clip[1]) for phrase,clip in _clips.copy().items()
             if clip[0]==profile and phrase in options+WAIT]
    if not matches or job.cancelled.is_set() or core.job is not job or not job.stage:
        return {}
    text,audio=secrets.choice([p for p in matches if p[0] in options] or matches)
    return dict(text=text,wav=audio,engine=profile['engine'],voice=profile['voice'])
