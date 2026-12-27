"""Lossless subset of first-person German. No guessing verbs, gender or subject."""
from .site import OWNER
import re

# First / third / second person. Prefer a review over guessed inflection.
FORMS={a:(b,c) for a,b,c in (
    ('trinke','trinkt','trinkst'),('mag','mag','magst'),('esse','isst','isst'),
    ('bevorzuge','bevorzugt','bevorzugst'),('lese','liest','liest'),
    ('liebe','liebt','liebst'),('höre','hört','hörst'),('nutze','nutzt','nutzt'),
    ('verwende','verwendet','verwendest'),('arbeite','arbeitet','arbeitest'),
    ('fahre','fährt','fährst'),('koche','kocht','kochst'),('spiele','spielt','spielst'),
    ('lerne','lernt','lernst'),('wohne','wohnt','wohnst'),('brauche','braucht','brauchst'),
    ('besitze','besitzt','besitzt'),('wünsche','wünscht','wünschst'),
    ('bin','ist','bist'),('habe','hat','hast'),('möchte','möchte','möchtest'),
    ('finde','findet','findest'),('gehe','geht','gehst'),('schlafe','schläft','schläfst'))}


def forms(text,owner=OWNER):
    """Return a self-contained note and addressed subordinate clause, or None."""
    words=text.strip().rstrip('.').split()
    if len(words)<3 or words[0].lower()!='ich' or any(not w.isalpha() for w in words):
        return None
    verbs=[i for i,w in enumerate(words) if w in FORMS]
    if len(verbs)!=1 or verbs[0] not in (1,len(words)-1):
        return None
    third,second=FORMS[words.pop(verbs[0])]
    body=' '.join(words[1:])
    if re.search(r'(?i)\b(ich|wir|unser\w*|mich|mir|du|euch|dein\w*|dich|dir|ihn|ihr\w*|uns|euer\w*|sein\w*|derzeit|hier|dort|jetzt|dafür|das|es|aber|weil|oder|wenn|dass|und|dies\w*)\b',body):
        return None
    if re.search(r'\b(?:an|ab|auf|um|aus|ein|vor|mit|zu|weg|fest|zurück)$',body):
        return None
    def possessive(stem):
        return re.sub(r'\bmein(e|en|em|er|es)?\b',lambda m:stem+(m[1] or ''),body)
    return owner+' '+third+' '+possessive('sein')+'.','du '+possessive('dein')+' '+second
