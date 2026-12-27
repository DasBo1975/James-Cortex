"""Local lexical evidence. Never use a similarity match as mutation authority."""
import re
import unicodedata
from collections import Counter
from math import log

# Small bilingual concept families. Related concepts are weaker than synonyms.
FAMILIES = """
projekt projekte projekts projekten vorhaben unterfangen project projects endeavour
arbeit arbeite arbeitest arbeitet arbeiten tätigkeit tätig beschäftigung beschäftigt work working
entwicklung entwickle entwickele entwickelt entwickeln entwickelst development develop developing
anwendung anwendungen software programm app programme anwendungsprogramm application program
fahrrad fahrräder fahrrades fahrrads rad drahtesel velo bike bicycle
auto autos wagen pkw kraftfahrzeug automobil fahrzeug car automobile
urlaub ferien vacation holiday
reise reisen trip journey
wohnort wohne wohnst wohnt wohnen zuhause wohnsitz lebe lebst lebt residence live living
kaffee kaffees coffee
tee tees tea
lieblingsfarbe lieblingsfarben lieblingsfarbton
farbe farben farbton color colour
geburtstag geburtsdatum birthday
vorliebe vorlieben bevorzugt bevorzuge lieblings mag mögt liebsten gerne gern prefer favorite favourite
hund hunde hundes dog
katze katzen cat
haustier haustiere pet pets
essen speise gericht mahlzeit food meal
getränk getränke drink beverage
buch bücher büchern books book
musik music
sport freizeitsport
freizeit hobby hobbies hobbys freizeitbeschäftigung
adresse anschrift address
"""
CONCEPT={w:line.split()[0] for line in FAMILIES.splitlines() for w in line.casefold().split()}
RELATED={'entwicklung':{'projekt','arbeit'},'anwendung':{'projekt','entwicklung'},
         'haustier':{'hund','katze'},'farbe':{'lieblingsfarbe'}}
WEAK=set("""ich du er sie es wir uns ihr mich dich dir mir deine deiner dein deinen deinem meines meine meinen seinem seine
eure unser unsere unseren dessen ihrem wie wann was welche welcher welches welchen wem wo wer wessen warum woher woran
dass damit oder aber bitte doch über von aus am den des auf unter das der die dem mit nach noch auch gerade jetzt
mal zuletzt früher aktuell aktuelle aktuelles aktuellen heute derzeit momentan heisst heissen name namen nennt nennen
trägt genannt lautet betrifft betreffend ist bist sind hast habe hat haben war waren wird mir sag sagen erzähle zeige
weisst weiss wissen kannst könntest erinnerst erinnern erinnerung erinnerungen notiz gespeichert steht eigentlich etwas
persönliches vorlieben allgemein haushalt allgemeines the this that how what's what which my your you me have can
do does called name named current currently tell remember about from there please""".split())
WEAK.update(('vorliebe','sein','wieder','schon','mehr','weiss','dabei','eine','einen','für','fur','zum','zur','und','das','ein','einer','bei','als','einmal'))

def fold(s):
    return unicodedata.normalize('NFC',s).casefold()

def stem(word):
    if word in CONCEPT:
        return CONCEPT[word]
    if word.startswith('lieblings') and len(word)>11:
        return CONCEPT.get(word[9:],word[9:])
    return word

def typo(a,b):
    # One insertion, deletion, substitution or transposition. No fuzzy identifiers.
    if min(len(a),len(b))<5 or abs(len(a)-len(b))>1 or not a.isalpha() or not b.isalpha():
        return False
    if len(a)>len(b):
        a,b=b,a
    i=next((k for k,c in enumerate(a) if c!=b[k]),len(a))
    if len(a)!=len(b):
        return a[i:]==b[i+1:]
    return a[i+1:]==b[i+1:] or (a[i:i+2]==b[i:i+2][::-1] and a[i+2:]==b[i+2:])

def weights(keys,vocabulary):
    result={}
    for key in keys:
        root=stem(key)
        if key in WEAK or root in WEAK:
            continue
        variants={family for alias,family in CONCEPT.items() if typo(key,alias)} if key not in CONCEPT else set()
        close=set()
        found=False
        for word in vocabulary:
            other=stem(word)
            if other in WEAK or word in WEAK:
                continue
            if root==other:
                score=1 if key==word else .84
                found=True
            elif other in RELATED.get(root,()):
                score=.45
            else:
                if other in variants or typo(root,other) or (other!=word and typo(key,word)):
                    close.add(other)
                continue
            result[word]=max(result.get(word,0),score)
        if not found and len(close)==1:
            for word in vocabulary:
                if stem(word) in close:
                    result[word]=max(result.get(word,0),.7)
    return result

def ranked(rows,matched,terms):
    evidence={}
    for row in rows:
        meta=row['metadata']
        content=terms(row['text'])
        scores={}
        for word in (content|terms(meta['topic'])) & matched.keys():
            k=stem(word)
            scores[k]=max(scores.get(k,0),matched[word]*(1 if word in content else .55))
        if scores:
            evidence[row['id']]=scores
    freq=Counter(k for item in evidence.values() for k in item)
    pool=[]
    for row in rows:
        scores=evidence.get(row['id'])
        if not scores:
            continue
        row['score']=sum(w*(1+log((1+len(evidence))/(1+freq[k]))) for k,w in scores.items())
        row['indirect']=max(scores.values())<.8
        pool.append(row)
    seen=set()
    direct=any(not r['indirect'] for r in pool)
    for row in sorted(pool,key=lambda r:(r['score'],r['metadata']['modified'],r['id']),reverse=True):
        if direct and row['indirect']:
            continue
        key=(fold(row['text']).strip(' .!'),row['metadata'].get('subjects_json'))
        if key not in seen:
            seen.add(key)
            yield row

def reservation(body):
    """Distinguish a reported belief or open question from a confirmed assertion."""
    t=fold(body)
    if re.search(r'^(?:ob|wer|wann|wo|warum|welche\w*|wie|was|wieso|woran|(?:ist|sind|habe|haben|bin|kann|können) (?:ich|wir|mein\w*|unser\w*|das|der|die|du))\b',t):
        return 'Das klingt nach einer offenen Frage. Welche gesicherte Aussage soll ich mir merken?'
    if re.search(r'\b(vielleicht|vermutlich|eventuell|wahrscheinlich|möglicherweise|angeblich|anscheinend|wohl|könnte\w*|würde\w*|vermute\w*|glaube|hoffe|unsicher|falls|womöglich)\b',t):
        return 'Das klingt noch unsicher. Ich speichere es nicht als Tatsache. Was steht bereits fest?'
    if re.search(r'\b(?:eben|zur zeit|im moment|vorübergehend|soeben|zur stunde)\b|(?<!ab )\bjetzt\b',t):
        return 'Das klingt nach einem vorübergehenden Zustand. Was gilt längerfristig?'
    return ''

def perspective(body,note,person,assistant):
    """Prefer a faithful labelled account when a grammatical rewrite is uncertain."""
    if note!=body:
        return note
    t=body.strip()
    # German relative clause with a speaker activity and optional named addressee.
    r=re.fullmatch(r'(?i)((?:das|der|die) [^,]+?),? ((?:an|mit|bei|in|für|über|auf) (?:dem|der|den|das)) ich (\w+)( und dich betrifft)?,? (.+?) (heißt|heisst|ist)',t)
    if r:
        from .wording import FORMS
        verb=FORMS.get(r[3].lower())
        if verb and not re.search(r'(?i)\b(?:ich|wir|uns|du|dich|dir|mein\w*|dein\w*)\b',r[1]+' '+r[5]):
            head=r[1][0].upper()+r[1][1:]
            more=' und '+r[1].split()[0].lower()+' '+assistant+' betrifft' if r[4] else ''
            return f'{head}, {r[2]} {person} {verb[0]}{more}, {r[6]} {r[5]}.'
    simple=re.fullmatch(r'(?i)(mein|dein)(?:e|en|er|em|es)? ([\w-]+) (?:(ist|heißt|heisst) (.+?)|(.+?) (ist|heißt|heisst))',t)
    if simple:
        value=simple[4] or simple[5]
        who=person if simple[1].casefold()=='mein' else assistant
        if not re.search(r'(?i)\b(?:ich|wir|uns|du|dich|dir|mein\w*|dein\w*)\b',value):
            possessive=who+('’' if who.casefold().endswith(('s','x','z')) else 's')
            return f'{possessive} {simple[2]} {simple[3] or simple[6]} {value}.'
    roles=[]
    if re.search(r'(?i)\b(?:ich|mich|mir|mein\w*)\b',t):
        roles.append('Ich = '+person)
    if re.search(r'(?i)\b(?:du|dich|dir|dein\w*)\b',t):
        roles.append('Du = '+assistant)
    if re.search(r'(?i)\b(?:wir|uns|unser\w*)\b',t):
        roles.append('Gruppe nicht einzeln bestimmt')
    return t+' ('+', '.join(roles)+')' if roles else note
