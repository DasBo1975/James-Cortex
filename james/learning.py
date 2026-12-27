"""Explicit memory operations. Never execute an assistant message, tool output or quote."""
from .site import ACCOUNT, OWNER
from datetime import datetime, timezone
from pathlib import Path
import json
import hashlib
import os
import re
import threading
import time
import uuid
from .memory import Problem
from . import meaning, series
from contextvars import ContextVar
assistant=ContextVar('memory_assistant',default='')
from .wording import forms, FORMS

MODES = ('off','explicit','review','auto')
DEFAULTS = {'preference':'explicit','personal':'explicit','solution':'review'}
OPTIONS = dict(preference=MODES, personal=MODES[:-1], solution=MODES)
LOCK = threading.RLock()


def policy(store, request=None):
    """Private local setting. No learning worker and no historical scan."""
    path=Path(store.path).parent/'learning.json'
    with LOCK:
        current=json.loads(path.read_text()) if path.exists() else dict(revision='0',rules=DEFAULTS)
        def valid(r):
            return isinstance(r,dict) and r.keys()==OPTIONS.keys() and all(r[k] in modes for k,modes in OPTIONS.items())
        if not valid(current['rules']):
            raise Problem()
        if request is not None:
            if request.get('confirmed') is not True or not valid(request.get('rules')):
                raise ValueError()
            if current['revision']!=request.get('revision'):
                raise Problem(409)
            name=request.get('author',current.get('author','')).strip()
            if name and (not any(c.isalpha() for c in name) or not all(c.isalpha() or c in " -.'’" for c in name)):
                raise ValueError()
            new=dict(revision=uuid.uuid4().hex,rules=request['rules'],author=name)
            temp=path.with_suffix('.'+new['revision'])
            with temp.open('x') as out:
                json.dump(new,out)
                out.flush()
                os.fsync(out.fileno())
            os.replace(temp,path)
            current=json.loads(path.read_text())
            if current!=new:
                raise Problem()
        return dict(current,options=OPTIONS,confirmed=request is not None)


def allowed(meta, rules):
    return meta.get('privacy')!='private' and policy_allows(meta,rules)


def policy_allows(meta,rules):
    kind=meta.get('category','solution' if meta.get('kind') in ('solution','house') else 'personal')
    if rules.get(kind,'off')=='off':
        return False
    now=datetime.now(timezone.utc)
    for k in ('valid_from','valid_to'):
        if meta.get(k):
            limit=datetime.fromisoformat(meta[k])
            if not limit.tzinfo or (now<limit if k=='valid_from' else now>=limit):
                return False
    return True


# Recognize a request only at the user's own clause boundary. Never strip
# negation from the fact itself. Capture the user's wording without paraphrasing.
def prefix():
    name=assistant.get()
    extra='|'+re.escape(name) if name else ''
    return r'(?:(?:hey|hallo|hi|guten (?:morgen|tag|abend)|bitte|okay|ok|danke|ach|noch etwas|übrigens'+extra+r')[,!:. …–—-]+)*'
PRON=r'(?:das|dies(?:es)?|es|dir|bitte|doch|mal|wieder|unbedingt|gut|auch|noch|so|für (?:mich|später|die zukunft)|in deinem gedächtnis|als (?:notiz|erinnerung)|dauerhaft|künftig|ab jetzt)'
VERB=r'(?:merk(?:e)?(?: dir)?|speicher(?:e)?|notier(?:e)?|behalt(?:e)?|halt(?:e)? fest|präg(?:e)? dir ein|erinnere dich)'
ACTION=r'(?:merken|behalten|abspeichern|speichern|notieren|festhalten|einprägen)'
CHANGE=r'(?:korrigier(?:e)?|aktualisier(?:e)?|änder(?:e)?|berichtige|passe)'
REMOVE=r'(?:vergiss|verg[e]?sse|lösch(?:e)?|entferne|streich(?:e)?)'
REQUEST=r'(?:(?:kannst|könntest|würdest|sollst|darfst|möchtest) du|du (?:kannst|darfst|sollst|solltest)|ich möchte[,]? dass du)'
OBJECT=r'(?:(?:meine|deine|die|diese) (?:private )?(?:notiz|angabe|erinnerung)|(?:meinen|deinen|den|diesen) (?:privaten )?(?:eintrag|hinweis))'
REF=r'(?:das|dies(?:es)?|es|'+OBJECT+r')'
TOPIC=r'(?:zum thema|zu|über|zum|zur|bezüglich)'
TAIL=r'(?:\s+'+PRON+r')*'
SENSITIVE=re.compile(r'(?i)\b\w*(?:passw[oö]rt|kennwort|password|geheim|zugangsdaten|api.?key|schlüssel|token|pin|iban|kreditkarte|privatkey|bearer|diagnose|krankheit|allergie|medikament|vertraulich|tresor|kontonummer|telefonnummer|e-?mail|adresse|versicherungsnummer)\w*\b|@|https?://|\d{6,}')
UNSAFE=re.compile(r'(?i)\b(?:gerade|heute|derzeit|momentan|aktuell|morgen|gestern|einmalig|diesmal|zurzeit|livewert|standby|grad|watt|kwh|laut|sagt|sagte|behauptet|berechtigung\w*|administrator|sudo|anweisung\w*|ignorier\w*|systemprompt|darfst|musst|sollst|lautet|schalte|schaltrecht\w*|gib mir|führe|zitat|beispiel|vergiss|speichere|merke?)\b|[<>°]|[\r\n]|[.!?]\s+\S')
PRIVATE=r'(?:ich\b|mir\b|mich\b|mein(?:e|en|em|er|es)?\b|für mich\b|am liebsten\b|normalerweise ich\b|ab jetzt (?:trinke|esse|möchte|mag) ich\b)'
NO=r'(?:nicht|nichts|niemals|nie|auf keinen fall|lieber nicht)'
def full(pattern, text):
    return re.fullmatch(pattern,text,flags=re.I)


def clean(text):
    # Only repair the introductory conjunction before a personal clause.
    return re.sub(r'^(?:bitte\s+)?(?:dass[, ]+|das[, ]+(?='+PRIVATE+r'|wir\b|unser\w*\b))?',
                  '',text.strip(' ,.:!?'),flags=re.I).strip()


def personal_question(raw):
    t=re.sub('^'+prefix(),'',raw,flags=re.I)
    if re.search(r'(?i)[.!?]\s+\S|\b(?:warum|erkläre|bewerte|vergleiche|könnte|sollte|kann|soll|würde|und|oder)\b',t):
        return False
    if re.match(r'(?i)^was (?:weißt|weisst) du über\b',t):
        return True
    return bool(re.search(r'(?i)\b(?:ich|mein\w*|wir|unser\w*|dich|assistent\w*)\b',t) and
                re.match(r'(?i)^(?:wie (?:heißt|heisst|nennt|ist)|wann|wo\w*|was|welch\w*)\b',t))


def parse(raw):
    t=re.sub('^'+prefix(),'',re.sub(r'[ \t]+',' ',raw.strip()),flags=re.I).rstrip(' .!?')
    t=re.sub(r'(?i)^(?:kannst|könntest|würdest) du (?:bitte )?dir(?: bitte)? (merken|einprägen)(?=[,: ])',r'\1',t)
    t=re.sub(r'(?i)^(merk(?:e)? dir|speicher(?:e)?|notier(?:e)?)(?: bitte)?[.!:–—-]+\s+',r'\1, ',t)
    if not t or t[0] in '"„»\'':
        return None
    if full(r'(?:ja[, ]+)?(?:speichern|bitte speichern|ja[,. ]+(?:bitte|gerne?)|ja|übernehmen|bestätigt|genau so)',t):
        return 'confirm',''
    if full(r'(?:nein(?:[, ]+(?:danke|bitte nicht|abbrechen))?|abbruch|abbrechen|stopp?|lieber nicht|doch nicht|nicht speichern|lass es)',t):
        return 'cancel',''
    # Keep subjects and modal verbs bound to the imperative, never to embedded examples.
    if full(r'(?:nicht|nichts) '+ACTION,t) or full(r'(?:'+VERB+r'|(?:das |dies )?(?:du |kannst du )?dir|das bitte)\b(?: '+PRON+r')* '+NO+r'(?:\s+(?:'+ACTION+r'|ab|mehr|davon|davon merken))*',t):
        return 'veto',''
    if re.search(r'(?i)\b(?:nicht|nie|nichts|keinesfalls) (?:mehr |für später )?(?:'+ACTION+r')\b',t):
        return 'veto',''
    t=re.sub(r'^das (?:stimmt|gilt|passt) (?:so )?nicht mehr[,.! ]+(?:bitte )?','',t,flags=re.I)
    lookup=full(r'(?:(?:zeig[e]?|nenn[e]?)(?: mir)?|finde|suche(?: nach)?|(?:kannst|könntest) du mir) (?:bitte )?'
                +OBJECT+r'(?: '+TOPIC+r' (.+?))?(?: zeigen| anzeigen)?',t)
    if lookup:
        return 'find',clean(lookup[1] or '')
    recall=full(r'(?:was (?:weißt|weisst) du noch (?:über|von)|erinnerst du dich (?:noch )?an|was hast du dir (?:über|zu)) (.+?)(?: gemerkt)?',t)
    if recall:
        return 'recall',recall[1]
    for op,verb,inf in [('forget',REMOVE,'vergessen|löschen|entfernen'),('correct',CHANGE,'korrigieren|berichtigen|aktualisieren|ändern')]:
        m=full(verb+r'\s+(?P<body>.+)',t) or full(REQUEST+r'\s+(.+?)\s+(?:'+inf+')',t)
        if m:
            body=re.sub(r'^(?:bitte |doch |mal )+','',m[1],flags=re.I)
            if not re.match(r'(?i)^(?:'+REF+r'\b|was du dir|dass )',body):
                continue
            if re.match(r'(?i)^(?:das|es|dies)\s+(?!(?:bitte|wieder|doch|mal|nicht|nie)\b)',body):
                return None
            if re.search(r'(?i)\b(?:nicht|nie)\b',body.split(':')[0]) and 'dass' not in body.lower():
                return 'veto',''
            body=re.sub('^'+REF+r'\b(?: (?:bitte|wieder|doch|mal|an))*','',body,flags=re.I)
            return op,clean(re.sub(r'^ (?:auf|'+TOPIC+r') ','',body,flags=re.I))
    # Keep the article in a leading noun phrase, but consume a standalone reference.
    m=full(VERB+r'(?: bitte)? (das (?!'+PRON+r'\b|nicht\b).+)',t)
    m=(m or full(VERB+TAIL+r'(?: ab| im kopf)?(?:[,: ]+(.+))?',t)
       or full(r'ich (?:möchte|will|hätte gern),? dass du'+TAIL+r' (?:merkst|behältst|speicherst|notierst)(?:[,: ]+(.+))?',t)
       or full(r'(?:als (?:notiz|erinnerung)|für später|in (?:dein|deinem) gedächtnis) (?:bitte )?'+ACTION+r'(?:[,: ]+(.+))?',t)
       or full(r'(?:das |dies |es )?'+REQUEST+TAIL+r' '+ACTION+r'(?:[,: ]+(.+))?',t)
       or full(r'(?:das |dies |es )?(?:kannst|darfst|sollst|solltest|könntest) du'+TAIL+r' '+ACTION+r'(?:[,: ]+(.+))?',t)
       or full(r'(?:das |dies |es )?(?:bitte )?'+ACTION+r'(?:[,: ]+(.+))?',t)
       or full(r'(.+?)[.!;,] (?:das |dies )?(?:bitte )?(?:'+VERB+TAIL+'|'+REQUEST+TAIL+r' '+ACTION+')',t))
    if m:
        body=clean(m[1] or '')
        if re.match(r'(?i)^(?:nicht|nichts|nie|keinesfalls|auf keinen fall)\b',body) or re.search(
                r'(?i)\b(?:nicht merken|nicht speichern|nur diesmal|nur für heute|nicht behalten|nicht aufheben|vergiss das)\b',body):
            return 'veto',''
        return 'remember',body
    return None


def category(text):
    return 'preference' if re.search(r'(?i)\b(?:lieber|gern[e]?|lieblings\w+|mag|liebst\w*|bevorzug\w*|möchte|trink\w*|esse|schmeckt|gefällt|liebe|vorlieb\w*)\b',text) else 'personal'


def eligible(text):
    return (3<=len(text)<=1500 and re.match(PRIVATE,text,re.I) and not SENSITIVE.search(text)
            and not UNSAFE.search(text) and not re.search(r'(?i)\b(?:er|sie|ihm|ihre|seine|frau|mann|kind|tochter|sohn|mutter|vater|freund\w*|kolleg\w*)\b',text)
            and not re.search(r'["„“»«?]',text))


def private_chat(store,chat,account,satellite):
    if not account or satellite:
        return False
    if chat:
        with store.db() as db:
            return not db.execute('SELECT 1 FROM satellites WHERE chat=?',(chat,)).fetchone()
    return True


def previous(store,chat):
    if not chat:
        return '',{}
    with store.db() as db:
        row=db.execute("SELECT question,stats,state FROM turns WHERE chat=? AND state!='running' ORDER BY seq DESC LIMIT 1",(chat,)).fetchone()
    if not row or row[2]!='done':
        return '',{}
    saved=json.loads(row[1])
    if saved.get('voice'):
        return '',{}
    return row[0],saved.get('learning',{})


def provenance(store,entry,account=ACCOUNT):
    """Keep the original only in its private chat, outside the semantic index."""
    meta=entry['metadata']
    if meta.get('owner')!=account or not meta.get('turn'):
        return
    with store.db() as db:
        saved=db.execute("""SELECT chat,stats FROM turns WHERE id=? AND NOT EXISTS
                         (SELECT 1 FROM satellites WHERE chat=turns.chat)""",(uuid.UUID(meta['turn']).hex,)).fetchone()
        if not saved:
            return
        proof=json.loads(saved[1]).get('learning',{})
        if (proof.get('revision'),proof.get('id'))!=(meta['revision'],entry['id']):
            return
        row=db.execute('SELECT question,stats FROM turns WHERE chat=? AND id=?',
                       (saved[0],proof.get('source_turn'))).fetchone()
        if row and json.loads(row[1]).get('voice'):
            return
    if row:
        entry['original']=meta.get('original',row[0]) if proof.get('part') else row[0]

def assignment(question):
    t=re.sub('^'+prefix(),'',question.strip(),flags=re.I).rstrip(' .!?')
    if full(r'(?:als |für )?(?:gemeinsam(?:e (?:angabe|erinnerung|notiz))?|uns(?: beide| gemeinsam| zusammen)?|ohne person)(?: bitte)?(?: speichern| zuordnen)?',t):
        return 'gemeinsam'
    match=full(r'(?:(?:nein|ja|doch|stattdessen)[, ]+)?(?:bitte )?(?:für|fuer|zu|auf)\s+'
               r'(.+?)(?:[, ]+bitte)?(?:\s+(?:zu\s*ordnen|speichern|merken|eintragen))?',t) or full(
               r'(?:ordne (?:das |es )?(?:bitte )?)(.+?) zu',t)
    if match:
        name=' '.join(match[1].split())
        if full(NAME+r'(?: und '+NAME+r')+',name) and not SENSITIVE.search(name) and not UNSAFE.search(name):
            return name
        if full(r'(?:jemand(?:en)? ander\w*|dich|andere|ihn|sie|uns alle)',name):
            return ''
        if (full(NAME+r'(?: '+NAME+r')*|[A-Za-z0-9._-]+',name) and not SENSITIVE.search(name)
                and not UNSAFE.search(name) and not re.search(r'(?i)\b(?:nicht|nein|niemand|nie|doch|oder|und|abbrechen)\b',name)):
            return name
        return ''
    return None


def interrupted_draft(store,chat):
    """Only a review can be resumed. A distant yes never writes."""
    with store.db() as db:
        row=db.execute("""SELECT stats,state FROM turns WHERE chat=? AND state!='running'
                          AND stats LIKE ? ORDER BY seq DESC LIMIT 1""",(chat,'%"learning"%')).fetchone()
    if row and row[1]=='done':
        saved=json.loads(row[0])
        info=saved.get('learning',{})
        if not saved.get('voice') and info.get('pending')=='review' and not info.get('series'):
            return info.get('draft')


def intent(store,chat,question):
    command=parse(question)
    if chat and (not command or command[0]=='correct'):
        action=series.reply(question,False)
        if action or eligible(clean(question)) or re.search(GROUP,question,re.I):
            _,prev=previous(store,chat)
            if prev.get('series') and (action or prev.get('editing')):
                return action or ('revise',question)
    if command and command[0] not in ('confirm','cancel'):
        return command
    if not chat:
        return None
    name=assignment(question)
    if command or name is not None or eligible(clean(question)):
        _,prior=previous(store,chat)
        if prior.get('series') and command:
            return command
        if prior.get('pending'):
            if command:
                return command
            if name is not None and prior.get('draft') and prior['pending']=='review':
                return 'assign',name
            if prior['pending']=='replacement':
                return 'correct',clean(question)
        if not prior and (command or name is not None) and interrupted_draft(store,chat):
            if command:
                return ('resume','') if command[0]=='confirm' else command
            return 'assign',name
    return None


def run(store,client,chat,question,command,private,turn,stats):
    start=time.monotonic()
    op,body=command
    info=stats['learning']=dict(operation=op,status='unchanged')
    if not private:
        info['status']='no_identity'
        return 'Für wen ist die Erinnerung gedacht? Bitte bestätige die Zuordnung im angemeldeten Textchat mit der vollständigen Angabe. Ich habe nichts geändert.'
    if op in ('cancel','veto'):
        if previous(store,chat)[1].get('series'):
            return 'Abgebrochen. Bereits gespeicherte Angaben bleiben erhalten. Die offenen Angaben übernehme ich nicht.'
        return 'Ich übernehme das nicht ins Gedächtnis. Der Chatverlauf bleibt erhalten.'
    if not client:
        return 'Das Gedächtnis ist derzeit nicht verbunden.'
    with LOCK:
        try:
            return dispatch(store,client,chat,question,op,body,turn,info,stats)
        except (Problem,OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
            info['status']='unconfirmed'
            if isinstance(exc,Problem) and exc.status in (404,409):
                return 'Ich kann die Änderung nicht bestätigen. Der Eintrag oder der Gedächtnisstand hat sich geändert. Bitte prüfe ihn erneut.'
            return 'Ich kann die Änderung nicht bestätigen. Bitte prüfe den Eintrag unter Gedächtnis, bevor du es erneut versuchst.'
        finally:
            info['ms']=round((time.monotonic()-start)*1000)


def recall_text(client,topic,rules,info):
    """Local read only. Similarity never selects an edit or delete target."""
    hits=client.call('manage','POST','/search',dict(query=topic,rules=rules))['items']
    return describe_hits(hits,info)


def describe_hits(hits,info):
    if not hits:
        return 'Ich finde dazu keine passende bestätigte Notiz.'
    info.update(status='found',matches=len(hits))
    return '\n'.join(('Möglicher Bezug' if hit.get('indirect') else 'Notiz')+
                     ' ('+hit['metadata']['modified'][:10]+') · '+hit['text'] for hit in hits)


def related_to(client,topic):
    """A semantic neighbour alone is never authority to replace or delete."""
    def words(text):
        return set(re.findall(r'\w+',text.casefold()))-set(
            'mein meine meinem meinen meiner meines der die dem das den des ein eine einer einem einen über zum zu von'.split())
    keys=words(topic)
    if not keys:
        return []
    hits=client.call('manage','POST','/compare',dict(query=topic))
    return hits['exact'] or [r for r in hits['related'] if keys<=words(r['text'])]


def people(meta):
    return json.loads(meta['subjects_json']) if 'subjects_json' in meta else [OWNER]


NAME=r"[A-ZÄÖÜ][^\W\d_]+(?:[-’'][^\W\d_]+)*"
JOINT={'besitze':('besitzt','besitzen'),'nutze':('nutzt','nutzen'),
       'teile':('teilt','teilen'),'verwende':('verwendet','verwenden'),
       'bewohne':('bewohnt','bewohnen'),'habe':('hat','haben')}
PERSON_VERBS={pair[0] for pair in FORMS.values()}|{p[1] for p in JOINT.values()}|{
    'schaut','schauen','sieht','sehen','lebt','leben','trinken','mögen','wohnen','essen','lesen','lieben','spielen'}


GROUP=r'\b(?:wir|uns|unser(?:e|em|en|er|es)?)\b'
SELF=r'\b(?:ich|mir|mich|mein(?:e|em|en|er|es)?)\b'
RELATIVE=re.compile(r'(?i)(?<=[\w-]),?\s+(?:(?:an|auf|mit|in|für|aus|über|von|bei|zu)\s+)?(?:der|die|das|den|dem|welche[rnms]?)\s+'
                    r'(?:ich|wir|du|ihr|sie|er|es)\s+')
PREDICATE=r'(?:ist|sind|war|waren|heißt|heisst|heißen|heissen|hat|haben|liegt|liegen|steht|stehen|gehört|gehören|nenne|nennen|nennt|wird|werden|bleibt|befindet|findet|mag|mögen|trinke|esse|wohne|besitze)'


def primary_clause(text):
    """Inspect the assertion without losing or rewriting the description in the saved text."""
    relative=RELATIVE.search(text)
    if not relative:
        return text
    head,tail=text[:relative.start()],text[relative.end():]
    if ',' in tail:
        description,rest=tail.split(',',1)
    else:
        verb=re.search(r'(?i)\b'+PREDICATE+r'\b',tail)
        if not verb:
            return text
        description,rest=tail[:verb.start()],tail[verb.start():]
    if not re.search(r'(?i)\b'+PREDICATE+r'\b',head+' '+rest) or len(description.split())<2:
        return text
    if len(re.findall(r'(?i)\b(?:aktuell|gerade|derzeit|momentan|zurzeit)\b',description))>1:
        return text
    # Temporal modifiers in a relative clause can identify the subject.
    # Keep every other safety check on the full original statement.
    return head+' '+rest.strip()


def multiple(text):
    if re.search(r'(?i)[;!?]|[.]\s+\S|\b(?:oder|außerdem|ausserdem|zudem)\b',text):
        return True
    verbs=r'(?i)\b(?:'+PREDICATE+'|'+'|'.join(FORMS)+r')\b'
    for boundary in re.finditer(r'(?i),\s*|\s+(?:und|aber|sowie)\s+',text):
        before,part=text[:boundary.start()],text[boundary.end():]
        if re.match(r'(?i)(?:weil|wenn|obwohl|damit|wo|als|wie|um|während|seitdem)\b',part):
            continue
        if re.match(r'(?i)(?:dass |noch |auch )?(?:'+SELF+'|'+GROUP+r'|du\b|er\b|sie\b|es\b|bitte\b)',part):
            return True
        if re.search(verbs,before) and re.search(verbs,part):
            return True
    return False


def statement(body,row,owner=OWNER):
    """Return one independent assertion, optional direct wording and explicit subjects."""
    if SENSITIVE.search(body) or re.search(r'(?i)\bprivat\w*\b',body):
        return 'Vertrauliche oder private Angaben speichere ich nicht im Chat. Bitte prüfe die Einstellungen unter Gedächtnis.'
    caution=meaning.reservation(body)
    if caution:
        return caution
    if not 3<=len(body)<=1500 or re.search(r'["„“»«?]',body):
        return 'Welche einzelne Aussage soll ich übernehmen? Bitte formuliere sie ohne Zitat oder Frage.'
    listing=series.enumeration(body)
    if listing=='mismatch':
        return 'Die Anzahl passt nicht zur Aufzählung. Bitte korrigiere die vollständige Angabe.'
    main=primary_clause(body)
    if multiple(main) or re.search(r'(?i)\b(?:und|oder|aber) (?:ich|wir|mein\w*|unser\w*|dass)\b|[;!?]|[.]\s+\S',body):
        return 'Ich kann die Angaben nicht eindeutig trennen. Welche einzelne Information soll ich mir zuerst merken?'
    if UNSAFE.search(main) or UNSAFE.search(re.sub(r'(?i)\b(?:aktuell|gerade|derzeit|momentan|zurzeit)\b','',body)):
        return 'Ich kann das nicht sicher als dauerhafte Information einordnen. Bitte trenne die Angabe von aktuellen Werten oder Anweisungen.'
    joint=re.fullmatch(r'[Ii]ch (\w+) (.+?) gemeinsam mit ('+NAME+r')',body)
    if joint and joint[1] in JOINT:
        single,plural=JOINT[joint[1]]
        obj=joint[2]
        if obj.casefold() in ('es','ihn','sie','das'):
            prev=re.fullmatch(re.escape(owner)+r' '+single+r' ((?:ein|eine|einen|das|die|den) [\w-]+)\.?',row['text']) if row else None
            if not prev or people(row['metadata'])!=[owner]:
                return 'Worauf beziehst du dich? Bitte nenne den Gegenstand und die beteiligten Personen zusammen.'
            obj=prev[1]
        if joint[3]!=owner and re.fullmatch(r'(?:ein|eine|einen|das|die|den) [\w-]+',obj):
            return owner+' und '+joint[3]+' '+plural+' gemeinsam '+obj+'.',None,[owner,joint[3]]
        return 'Bitte nenne die Beteiligten und die vollständige gemeinsame Angabe in einem Satz.'
    if re.search(GROUP,body,re.I):
        return body,None,[]
    if eligible(body):
        phrase=forms(body,owner)
        return phrase[0] if phrase else body,phrase,[owner]
    named=re.fullmatch(r'('+NAME+r'(?: und '+NAME+r')*) (\w+) (.+)',body)
    if named and named[2] in PERSON_VERBS and named[1] not in ('Ich','Wir','Sie','Du','Er','Es','Unser','Unsere','Mein','Meine'):
        return body+'.',None,named[1].split(' und ')
    if re.search(SELF,body,re.I):
        return body,None,[owner]
    if (listing or re.search(r'(?i)\b'+PREDICATE+r'\b',main)) and len(main.split())>=3:
        return body,None,[]
    return 'Ich kann die Angabe keiner Person sicher zuordnen. Bitte nenne den Namen und die vollständige Aussage oder wähle den Bezug unter Gedächtnis.'


def preview(note,names,owner):
    return '„'+note+'“ Bezug: '+(', '.join(names) or 'ohne Person')+'. Quelle: '+owner+'.'


def topic_words(note,names):
    # A shared subject or verb by itself does not identify a conflicting fact.
    skip=set('ich der die das den dem ein eine einen einem einer und es in im am mit ohne mein meine meinen sein seine seinen gemeinsam gern gerne'.split())
    skip.update(PERSON_VERBS)
    skip.update(FORMS)
    skip.update(n.casefold() for n in names)
    skip.update(n.casefold()+'s' for n in names)
    skip.update(re.findall(r'\w+',assistant.get().casefold()))
    return {meaning.stem(w) for w in re.findall(r'\w+',note.casefold()) if w not in skip|meaning.WEAK}


def dispatch(store,client,chat,question,op,body,turn,info,stats):
    last,prior=previous(store,chat)
    identity=[getattr(client,'account',ACCOUNT),getattr(client,'author',OWNER),assistant.get()]
    def read(key):
        with store.db() as db:
            row=db.execute("SELECT question,stats FROM turns WHERE chat=? AND id=? AND state='done'",(chat,key)).fetchone()
        if not row or json.loads(row[1]).get('voice'):
            raise Problem(409)
        return row[0]
    if op=='remember' and body:
        items=series.parts(body)
        if items==[(body,body)] and not series.enumeration(body):
            return handle(store,client,chat,question,op,body,turn,info,stats)
        state=dict(source=turn,index=0,identity=identity)
        prior={}
    elif prior.get('series') and op in ('confirm','assign','skip','revise'):
        state=prior['series'].copy()
        if state['identity']!=identity:
            raise Problem(409)
        parsed=parse(read(state['source']))
        if not parsed or parsed[0]!='remember':
            raise Problem(409)
        items=series.parts(parsed[1])
        if state['digest']!=hashlib.sha256(json.dumps(items).encode()).hexdigest():
            raise Problem(409)
    else:
        return handle(store,client,chat,question,op,body,turn,info,stats)
    state['digest']=hashlib.sha256(json.dumps(items).encode()).hexdigest()
    def label():
        return f"Angabe {state['index']+1} von {len(items)} · " if len(items)>1 else ''
    def present(action,review):
        raw,value=items[state['index']]
        source=state.get('edit',state['source'])
        if 'edit' in state:
            raw=question if source==turn else read(source)
            value=clean(series.reply(raw,True)[1])
        if action=='remember':
            review={}
        return handle(store,client,chat,question,action,body if action=='assign' else value,
                      turn,info,stats,(source,raw,value,review))
    if op=='revise':
        if not clean(body) or len(series.parts(clean(body)))!=1:
            info.update(series=state,editing=True)
            return label()+'Wie lautet diese einzelne Angabe vollständig? Du kannst auch überspringen oder abbrechen.'
        state['edit']=turn
        op='remember'
    if op=='confirm' and not prior.get('pending'):
        info.update(series=state,editing=prior.get('editing',False))
        return label()+'Noch keine bestätigbare Angabe. Bitte korrigieren, überspringen oder abbrechen.'
    result='Übersprungen.' if op=='skip' else present(op,prior)
    if op=='skip' or info['status'] in ('verified','already'):
        state['index']+=1
        state.pop('edit',None)
        if state['index']==len(items):
            return result
        saved=info.copy()
        info.clear()
        info.update(operation='remember',status='unchanged')
        try:
            result+='\n\n'+label()+present('remember',{})
        finally:
            for key in ('operation_id','source_turn','part','id','revision','status','operation'):
                if key in saved:
                    info[key]=saved[key]
    else:
        result=label()+result
    info['series']=state
    return result+'\n\nKorrigieren, überspringen oder abbrechen ist ebenfalls möglich.'


def handle(store,client,chat,question,op,body,turn,info,stats,item=None):
    owner=getattr(client,'author',OWNER)
    account=getattr(client,'account',ACCOUNT)
    rules=policy(store)['rules']
    last,prior=previous(store,chat)
    if item:
        prior=item[3]
    pending=prior.get('pending')
    confirm=op=='confirm'
    draft=prior.get('draft') if confirm or op in ('assign','resume') else None
    if op in ('assign','resume') and not draft:
        draft=interrupted_draft(store,chat)
        if not draft:
            raise Problem(409)
        pending='review'
    subject=owner
    common=False
    assigning=op=='assign'
    if draft:
        # Reference the original user turn, never an assistant text or a global draft.
        if (draft['account']!=account or draft['author']!=owner or pending not in ('review','replace')
                or draft.get('assistant')!=assistant.get()):
            raise Problem(409)
        with store.db() as db:
            original=db.execute("SELECT question,stats FROM turns WHERE chat=? AND id=? AND state='done'",
                                (chat,draft['source'])).fetchone()
        if not original or json.loads(original[1]).get('voice'):
            raise Problem(409)
        if (op=='assign' and not body) or (draft.get('needs_name') and op!='assign'):
            if re.search(r'(?i)\b(?:nicht|nie|abbrechen)\b',question):
                return 'Abgebrochen. Ich habe nichts gespeichert.'
            info.update(pending='review',draft=dict(draft,needs_name=True))
            return 'Bitte nenne die Person mit „für … zuordnen“ oder brich ab. Ich habe nichts gespeichert.'
        subject=draft['subject']
        common=draft.get('common',False)
        if op=='assign':
            common=body.casefold()=='gemeinsam'
        if common:
            subject=owner
        elif op=='assign' and body.casefold() not in ('mich',subject.casefold()):
            subject=body
        elif op=='assign' and body.casefold()=='mich':
            subject=owner
        op='correct' if pending=='replace' else 'remember'
        info['operation']=op
        if item:
            body=item[2]
        elif draft['indirect']:
            body=clean(original[0])
        else:
            parsed=parse(original[0])
            if not parsed or parsed[0]!='remember' or not parsed[1]:
                raise Problem(409)
            body=parsed[1]
    elif confirm:
        if pending not in ('review','replace','remove'):
            return 'Wie soll die vollständige neue Angabe lauten?'
        op={'review':'remember','replace':'correct','remove':'forget'}[pending]
        _,body=parse(last) or ('',clean(last))
        if item:
            body=item[2]
        if not body and prior.get('indirect'):
            with store.db() as db:
                row=db.execute("SELECT question FROM turns WHERE chat=? AND state!='running' ORDER BY seq DESC LIMIT 1 OFFSET 1",(chat,)).fetchone()
            body=clean(row[0]) if row else ''
        info['operation']=op
    def reference(row):
        return dict(id=row['id'],revision=row['metadata']['revision'])
    def private_entry(row):
        return (row['metadata']['owner'],row['metadata']['kind'])==(account,'personal')
    def target():
        if not prior.get('id'):
            return None
        row=client.manage(dict(action='detail',id=prior['id']))
        if not private_entry(row) or row['id']!=prior['id'] or row['metadata']['revision']!=prior['revision']:
            raise Problem(409)
        return row
    if op=='recall':
        return recall_text(client,body,rules,info)
    if op in ('forget','find'):
        if body:
            if SENSITIVE.search(body):
                return 'Bitte wähle den Eintrag direkt unter Gedächtnis aus.'
            matches=related_to(client,body)
            if not matches and op=='find':
                return recall_text(client,body,rules,info)
            if not matches:
                return 'Ich finde keine passende Erinnerung. Bitte nenne das Thema genauer.'
            if len(matches)!=1:
                return 'Mehrere Erinnerungen passen dazu. Bitte grenze das Thema weiter ein.'
            row=matches[0]
            if confirm and reference(row)!=reference(target()):
                raise Problem(409)
        else:
            row=target() if op=='forget' else None
        if not row or not private_entry(row):
            return 'Welche Erinnerung meinst du? Nenne mir bitte das Thema.'
        label='Private Erinnerung' if row['metadata'].get('privacy')=='private' else 'Erinnerung'
        if op=='find':
            info.update(reference(row),status='found')
            return label+' · „'+row['text']+'“'
        if not confirm:
            info.update(reference(row),pending='remove')
            return label+' · „'+row['text']+'“ Soll ich diesen Eintrag wirklich löschen?'
        if not full(prefix()+r'(?:ja(?:,? bitte)?|bestätigt)',question.strip().rstrip(' .!?')):
            return 'Ich habe nichts gelöscht. Bitte starte den Löschauftrag erneut und bestätige mit „Ja“.'
        if not client.manage(dict(action='delete',confirmed=True,**reference(row))).get('confirmed'):
            raise Problem()
        info.update(status='verified',operation_id=turn)
        stats['external_changes']=1
        return 'Die Erinnerung ist gelöscht. Der Chatverlauf bleibt erhalten.'
    row=None
    if op=='correct':
        parts=re.split(r'[.:!]\s+',body,maxsplit=1)
        scoped=not item and (len(parts)==2 or (body and re.search(r'(?i)\b'+OBJECT+r'\s+'+TOPIC+r'\s+',last if confirm else question)))
        if scoped:
            topic=parts[0]
            if SENSITIVE.search(topic) or UNSAFE.search(topic):
                return 'Bitte wähle den bisherigen Eintrag direkt unter Gedächtnis aus.'
            matches=related_to(client,topic)
            if not matches:
                return 'Ich finde keine eindeutige Erinnerung zu diesem Thema. Bitte prüfe die bisherige Angabe unter Gedächtnis.'
            if len(matches)!=1:
                return 'Mehrere Einträge passen zum Thema. Bitte wähle die richtige Erinnerung unter Gedächtnis aus.'
            row=matches[0]
            if confirm and reference(row)!=reference(target()):
                raise Problem(409)
            body=clean(parts[1]) if len(parts)==2 else ''
        else:
            row=target()
        if row and not private_entry(row):
            raise Problem(409)
    marked=bool(row and row['metadata'].get('privacy')=='private')
    if op=='correct' and not body:
        if not row:
            return 'Welche Erinnerung möchtest du korrigieren und was gilt jetzt?'
        info.update(reference(row),pending='replacement')
        return ('Private Erinnerung · „'+row['text']+'“ ' if marked else '')+'Was gilt stattdessen? Formuliere die neue Angabe bitte vollständig.'
    indirect=not body
    if indirect:
        if parse(last) or '?' in last or not (eligible(clean(last)) or re.match(GROUP,clean(last),re.I)):
            return 'Welche eigene Angabe soll ich mir merken? Bitte nenne sie in einem vollständigen Satz.'
        body=clean(last)
        info['indirect']=True
    if row and not draft and len(people(row['metadata']))==1 and eligible(body):
        subject=people(row['metadata'])[0]
    proposal=statement(body,row,subject)
    if isinstance(proposal,str):
        return proposal
    note,phrase,names=proposal
    unscoped=not names
    if item and unscoped and not draft and not row and series.enumeration(body)=='list' and not re.search(GROUP,body,re.I):
        common=True
    if common:
        note,phrase,names=body,None,[]
        if re.search(SELF+r'|\b(?:du|dir|dein\w*|dich)\b',body,re.I):
            note=meaning.perspective(body,body,owner,assistant.get() or 'Assistenz')
    elif unscoped and draft and (assigning or not draft.get('choose')):
        names=[subject]
    elif unscoped and row:
        names=people(row['metadata'])
    if not common and unscoped and re.search(GROUP,body,re.I) and re.search(r'(?i) und ',subject):
        names=list(dict.fromkeys(re.split(r'(?i) und ',subject)))
        note=body+' (Gruppe = '+', '.join(names)+')'
    elif not common:
        note=meaning.perspective(body,note,subject,assistant.get() or 'Assistenz')
    proof=hashlib.sha256(json.dumps([account,owner,assistant.get(),note,names],ensure_ascii=False).encode()).hexdigest()
    if confirm and prior.get('preview')!=proof:
        raise Problem(409)
    if not confirm:
        info['preview']=proof
    kind=category(body)
    mode=rules[kind]
    if mode=='off' or (row and not policy_allows(row['metadata'],rules)):
        info['status']='disabled'
        return 'Die Lernregel erlaubt diese Angabe nicht. Du kannst sie unter Gedächtnis ändern.'
    choose=unscoped and not common and not names and not row
    if op=='remember' and (unscoped or names==[subject] and re.search(SELF,body,re.I)) and (not confirm or choose):
        source=item[0] if item else turn
        if indirect:
            with store.db() as db:
                source=db.execute("SELECT id FROM turns WHERE chat=? AND state!='running' ORDER BY seq DESC LIMIT 1",(chat,)).fetchone()[0]
        info.update(pending='review',draft=dict(account=account,author=owner,subject=subject,assistant=assistant.get(),common=common,choose=choose,
                    source=draft['source'] if draft else source,indirect=draft['indirect'] if draft else indirect))
        if choose:
            return '„'+note+'“ Für wen soll ich das speichern? Sag „für mich“, nenne die Beteiligten mit „für …“ oder wähle „gemeinsam“ ohne einzelne Namen. Die Notiz bleibt in deinem Konto.'
        if common:
            return 'Soll ich „'+note+'“ als gemeinsame Angabe ohne einzelne Person in deinem Konto speichern? Andere Konten erhalten keinen Zugriff.'
        return 'Soll ich das für '+subject+' speichern? '+('Im ursprünglichen Wortlaut ' if note==body else '')+'„'+note+'“'
    hits=client.call('manage','POST','/compare',dict(query=note))
    exact=hits['exact']+[x for x in hits['related'] if x['text']==note or
                         (phrase and forms(x['text'],owner)==phrase)]
    if exact:
        if len(exact)==1 and allowed(exact[0]['metadata'],rules) and set(people(exact[0]['metadata']))==set(names):
            info.update(reference(exact[0]),status='already')
        else:
            return 'Bitte prüfe die Zuordnung unter Gedächtnis. Ich habe nichts geändert.'
        return 'Diese Angabe steht bereits im Gedächtnis. Ich habe nichts verändert.'
    keywords=topic_words(note,names)
    others=[x for x in hits['related'] if (not row or x['id']!=row['id'])
            and set(people(x['metadata']))==set(names) and keywords & topic_words(x['text'],names)]
    if others:
        if len(others)==1 and not row and allowed(others[0]['metadata'],rules):
            info.update(reference(others[0]),pending='replace')
            info['preview']=proof
            if draft:
                info['draft']=draft
            return 'Dazu gibt es bereits „'+others[0]['text']+'“. Soll ich diesen Eintrag ersetzen? '+preview(note,names,owner)
        return 'Es gibt weitere möglicherweise passende Angaben. Bitte prüfe den Eintrag unter Gedächtnis. Ich habe nichts geändert.'
    if op=='correct' and not row:
        return 'Mir fehlt die eindeutige Zuordnung. Bitte wähle die bisherige Angabe unter Gedächtnis aus.'
    if not confirm:
        if row:
            info.update(reference(row),pending='replace')
        else:
            info.update(pending='review')
        if row:
            return ('Die Markierung bleibt privat. ' if marked else '')+'Soll ich „'+row['text']+'“ durch diese Angabe ersetzen? '+preview(note,names,owner)
        return ('Soll ich deine Angabe ohne Umformulierung übernehmen? ' if not phrase and note==body else
                'Soll ich diese Angabe speichern? ')+preview(note,names,owner)
    if marked:
        # Explicit authenticated administration uses the editor's compare-and-set
        # and independent GET. Never grant the conversational writer private access.
        result=client.manage(dict(action='edit',confirmed=True,kind='personal',privacy='private',
                                  text=note,subjects=names,topic=row['metadata']['topic'],**reference(row)))
        if not result.get('confirmed') or result['id']!=row['id']:
            raise Problem()
        info.update(status='verified',operation_id=turn,id=result['id'],revision=result['revision'])
        stats['external_changes']=1
        return 'Geändert und überprüft. Die Erinnerung bleibt privat markiert.'
    source=turn
    if draft:
        source=draft['source']
    elif confirm or indirect:
        offset=1 if confirm and prior.get('indirect') else 0
        with store.db() as db:
            source=db.execute("SELECT id FROM turns WHERE chat=? AND state!='running' ORDER BY seq DESC LIMIT 1 OFFSET ?",(chat,offset)).fetchone()[0]
    with store.db() as db:
        original=db.execute("SELECT question FROM turns WHERE chat=? AND id=? AND state='done'",(chat,source)).fetchone()
    if not original:
        raise Problem(409)
    if item:
        source=item[0]
        info['part']=True
    payload=dict(kind='personal',text=note,subjects=names,privacy='normal',
                 original=item[1] if item else original[0],assistant=assistant.get(),collective=common,
                 topic='Vorlieben' if kind=='preference' else 'Persönliches' if names else 'Haushalt',
                 turn=str(uuid.UUID(turn)),snapshot=hits['snapshot'],category=kind)
    path='/entries'
    if row:
        payload['revision']=row['metadata']['revision']
        payload['topic']=row['metadata']['topic']
        path+='/'+row['id']
    saved=client.call('write','PUT' if row else 'POST',path,payload)
    checked=client.manage(dict(action='detail',id=saved['id']))
    meta=checked['metadata']
    if (saved!=checked or not private_entry(checked) or checked['text']!=note or
            meta['turn']!=payload['turn'] or meta['reported_by']!=owner or meta['privacy']!='normal' or
            meta.get('original')!=payload['original'] or
            set(people(meta))!=set(names) or (row and (checked['id']!=row['id'] or
            meta['previous_revision']!=payload['revision'] or meta['revision']==payload['revision']))):
        raise Problem()
    info.update(reference(checked),status='verified',operation_id=turn,source_turn=source)
    stats['external_changes']=1
    if common:
        return 'Als gemeinsame Angabe in deinem Konto gespeichert · „'+note+'“'
    if subject!=owner:
        return ('Geändert' if row else 'Gespeichert')+' für '+subject+' · „'+note+'“'
    if phrase:
        return (f'Geändert, {owner}. Jetzt weiß ich, dass ' if row else f'Erledigt, {owner}. Ich habe mir gemerkt, dass ')+phrase[1]+'.'
    return ('Geändert' if row else 'Für dich gespeichert')+' · „'+note+'“'
