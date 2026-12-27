"""Explicit memory requests. Persist positions and turn references, never a copy of the queue."""
import re

SUBJECT=r'(?:ich|wir|mein(?:e|en|em|er|es)?|unser(?:e|en|em|er|es)?)\b'
BREAK=re.compile(r'(?i)(?:;\s*|(?<!\d)\.\s+|\s+(?:außerdem|ausserdem|zudem)\s+|'
                 r'(?:,\s*(?:(?:und|sowie) )?|\s+(?:und|sowie) )(?=(?:dass )?'+SUBJECT+r'))')
DETAIL=re.compile(r'(?i)^(?:nämlich|und zwar|genauer(?: gesagt)?|insbesondere|das heißt|weil|darunter|vor allem)\b')
ITEM=r"[^\W\d_][\w'-]*(?: [^\W\d_][\w'-]*){0,2}"
LIST=re.compile(ITEM+r'(?:(?:,\s*| und | sowie | & )'+ITEM+r')+')
COUNTS='null eins zwei drei vier fünf sechs sieben acht neun zehn elf zwölf'.split()


def parts(body):
    if not body or re.search(r'[?„“"»«]',body):
        return [(body,body)]
    result=[]
    start=0
    for m in BREAK.finditer(body):
        left=body[start:m.start()].strip(' ,')
        if not left or (' ' not in left and not m[0].startswith((';','.'))):
            continue
        if not m[0].startswith((';','.')) and not re.search(r'(?i)\b(?:ist|sind|war|habe|bin|mag|hat|haben|wohne|trinke|esse|besitze|liebe|heiße|[\wäöü]{3,}(?:en|te|st))\b',left):
            continue
        result.append((start,m.start()))
        start=m.end()
    result.append((start,len(body)))
    groups=[]
    for start,end in result:
        piece=body[start:end].strip(' ,')
        if not piece:
            continue
        if groups and (DETAIL.match(piece) or LIST.fullmatch(piece) and not re.search(
                r'(?i)\b(?:ist|sind|hat|haben|mag|lebt|wohnt|ich|wir|oder)\b',piece)):
            first,_,text=groups[-1]
            groups[-1]=(first,end,text+': '+piece)
        else:
            groups.append((start,end,re.sub(r'(?i)^(?:(?:und|außerdem|ausserdem|zudem) )?(?:dass )?','',piece)))
    if not groups:
        return [(body,body)]
    return [(body[start:end].strip(' ,'),text) for start,end,text in groups]


def enumeration(text):
    head,_,tail=text.partition(': ')
    if not tail or not LIST.fullmatch(tail):
        return None
    numbers=re.findall(r'(?i)\b(?:\d+|'+'|'.join(COUNTS)+r')\b',head)
    if len(numbers)==1:
        n=numbers[0].lower()
        count=int(n) if n.isdigit() else COUNTS.index(n)
        if count!=len(re.split(r',\s*| und | sowie | & ',tail)):
            return 'mismatch'
    return 'list'


def reply(question,editing):
    t=question.strip(' .!?')
    if re.fullmatch(r'(?i)(?:bitte )?(?:überspringen|ueberspringen|weiter|auslassen|überspringe? (?:das|diese angabe)|skip)(?: bitte)?',t):
        return 'skip',''
    m=re.fullmatch(r'(?i)(?:bitte )?(?:korrigieren|korrektur|ändern|korrigiere? das|stattdessen)(?: bitte)?(?:[,:. ]+(.+))?',t)
    if m:
        return 'revise',m[1] or ''
    if editing:
        return 'revise',t
