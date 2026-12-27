"""Separate execution evidence from free text and catalogue reads."""
import re
from .i18n import strings
from . import context

CLARIFY = 'Ich habe nichts geschaltet. Welches Gerät soll ich wie schalten?'
READ_UNVERIFIED = 'Den angefragten Zustand kann ich nicht sicher bestätigen.'
UNVERIFIED = 'Ich kann die Änderung nicht bestätigen. Ich versuche sie nicht erneut.'


def unresolved(question):
    """Only request clarification. Never derive a write or repair an ASR token."""
    s = ' '.join(context.words(context.norm(question)))
    s = re.sub(r'^(?:hey )?james ', '', s)
    if '?' in question or re.match(
            r'^(?:ist|sind|war|waren|bleibt|geht|zeigt|laeuft|wie|was|wann|wo|wer|warum|wieso|'
            r'welche\w*|sieht|kennst|weisst|pruefe?|lies|zeig\w*|erzaehl\w*)\b', s):
        return False
    return bool(re.search(r'\b(?:an|aus|ein|(?:an|ein|aus)(?:schalten|machen)|dimmen)(?: bitte)?$',s)
                or re.match(r'^(?:bitte )?(?:schalte?|dimme?)\b',s))


def status(actions):
    """Only a write receipt from this turn can confirm a change."""
    writes = [a for a in actions if a.get('kind') in ('switch','dim')]
    if not writes:
        return 'none'
    if len(writes)!=1:
        return 'unknown'
    a = writes[0]
    before, after = a.get('before') or {}, a.get('after') or {}
    wanted = a.get('raw_expected') if a['kind']=='dim' else a.get('requested')
    def matches(row):
        v = row.get('value')
        if a['kind']=='switch':
            return type(wanted) is bool and v is wanted
        return type(wanted) is int and type(v) in (float,int) and wanted == v
    def measured(row):
        return row.get('ack') is True and type(row.get('ts')) is int and row['ts']>0
    if a.get('state')=='confirmed' and a.get('target') and measured(before):
        if (a.get('reason')=='already' and not a.get('attempted') and not a.get('submitted')
                and matches(before)):
            return 'already'
        if (a.get('attempted') is True and a.get('submitted') is True
                and type(a.get('sent_ms')) is int and a['sent_ms']>0
                and measured(after) and after['ts']>before['ts'] and after['ts']>=write_floor(a)
                and not matches(before) and matches(after)):
            return 'verified'
    return 'unknown' if a.get('attempted') or a.get('submitted') else 'none'


def write_floor(action):
    source=action.get('source_floor_ms')
    if (action.get('source')=='ioBroker' and action.get('tool')=='Simple-API'
            and type(source) is int and source>0):
        return source
    return action['sent_ms']


def checked_write(text, stats, target, requested):
    result = status(stats['actions'])
    action = next((a for a in stats['actions'] if a.get('kind') in ('dim','switch')), {})
    if (action.get('target') != target or type(action.get('requested')) is not type(requested)
            or action.get('requested') != requested
            or action.get('kind') != ('switch' if type(requested) is bool else 'dim')):
        result = 'unknown'
    if result=='verified' and stats.get('external_changes')!=1:
        result='unknown'
    stats['switch_proof'] = result
    if (action.get('state')=='denied' and action.get('reason')=='WriteDenied'
            and action.get('source')=='ioBroker' and action.get('target')==target
            and action.get('attempted') and not action.get('submitted')):
        stats['switch_proof']='denied'
        return strings()['broker']['writeDenied']
    if result=='verified':
        return text
    if result=='already':
        return 'Der gewünschte Zustand war bereits erreicht. Es war keine Schaltung nötig.'
    if result=='none':
        return 'Ich konnte die Schaltung nicht ausführen. Ich habe nichts geschaltet.'
    return UNVERIFIED


# Defence in depth for unsolicited claims in the read-only conversation path.
# This check never authorizes or triggers an operation.
def claims_change(text):
    s = ' '.join(context.words(context.norm(text)))
    result = r'(?:an|aus|ein|um|ab)ge(?:schaltet|macht)|geschaltet|gedimmt|aktiviert|deaktiviert|eingestellt|heruntergedimmt|hochgedimmt'
    # Exempt negated actions, not a whole sentence containing "nicht".
    s = re.sub(r'\b(?:nicht|nichts|nie) (?:selbst )?(?:'+result+r')\b','',s)
    return bool(re.search(r'\b(?:habe|hab|habs|haben|wurde[n]?|ist jetzt|ist nun|erfolgreich|erledigt)\b.*\b(?:'+result+r')\b', s)
                or (re.search(r'\b(?:'+result+r')(?: erfolgreich)?$',s)
                    and not re.search(r'\b(?:ist|sind|war|waren|bleibt|bleiben|nicht|kein|keine|ob|wenn)\b',s))
                or re.search(r'\b(?:ich schalte|ich dimme|ich mache)\b.*\b(?:an|ein|aus|prozent)$',s)
                or re.search(r'\b(?:ist|sind) (?:jetzt|nun) (?:an|aus|ein)$',s)
                or re.search(r'\b(?:auftrag|schaltung|befehl)\b.*\b(?:erledigt|ausgefuehrt|bestaetigt)$',s)
                or re.fullmatch(r'(?:(?:ja|ok|okay|alles|wie gewuenscht) )*(?:erledigt|ausgefuehrt|'+result+r')',s))


def claims_memory(text):
    s=' '.join(text.casefold().split())
    return bool(re.search(
        r'\b(?:ich (?:hab(?:e)?|habs|habe es)|das habe ich|hab ich|wurde|ist jetzt|erfolgreich|ich habe mir)\b'
        r'.*\b(?:gemerkt|gespeichert|notiert|vergessen|gelöscht|abgespeichert|hinterlegt|aktualisiert|korrigiert|eingetragen)\b'
        r'|\b(?:ich merke mir|ich speichere (?:das|es)|ich werde mir .* merken|ich vergesse das|habe ich mir gemerkt)\b'
        r'|^(?:alles klar[,! ]+|okay[,! ]+|für dich |dauerhaft )*(?:gemerkt|gespeichert|gelöscht|notiert|vergessen)\b',s))


def checked_text(parts, stats):
    """Release complete sentences only. A partial streamed claim must not leak."""
    # A complete Markdown row or heading can be shown while the paragraph
    # continues. Keep checking its prefix until the original sentence boundary.
    prefix = pending = ''
    for chunk in parts:
        pending += chunk
        while True:
            end = re.search(r'[.!?](?:\s+|$)|(?m:^[ \t]*(?:#{1,6}\s|[-*+]\s|\|)[^\n]*\n)|\n\n', pending)
            if not end:
                break
            sentence, pending = pending[:end.end()], pending[end.end():]
            checked=prefix+sentence
            prefix='' if re.search(r'[.!?]\s*$',sentence) else checked
            if claims_memory(checked):
                stats['guard_reason']='unverified_memory'
                yield 'Eine Änderung im Gedächtnis kann ich nicht bestätigen.'
                return
            if claims_change(checked):
                stats['guard_reason']='unverified_switch'
                yield READ_UNVERIFIED if stats.get('intent')=='status' else CLARIFY
                return
            yield sentence
    if pending:
        if claims_memory(prefix+pending):
            stats['guard_reason']='unverified_memory'
            yield 'Eine Änderung im Gedächtnis kann ich nicht bestätigen.'
        elif claims_change(prefix+pending):
            stats['guard_reason']='unverified_switch'
            yield READ_UNVERIFIED if stats.get('intent')=='status' else CLARIFY
        else:
            yield pending
