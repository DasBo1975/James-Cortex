"""MCPHub selects the grant. Only implemented read protocols can be dispatched."""

IO='iobroker-local-ki-'
# Describe the native contracts. No query rewriting, ranking or extra calls.
IO_NOTES={
    'search_objects': 'Ein zusammenhängender Teilstring in ID oder Name, unabhängig von Großschreibung. '
                      'Synonyme und Schreibvarianten einzeln suchen. Kein Treffer gilt nur für diese Suche. '
                      'Treffer sind Metadaten, Werte liefert get_states.',
    'list_devices': 'room ist der genaue Raumname. Die Erkennung ist kein vollständiges Inventar. '
                    'Für weitere IDs gibt es search_objects, für Livewerte get_states.',
    'list_rooms': 'Sehr große Gesamtliste aller Räume und Mitglieder, auch Kanäle ohne Messwert. '
                  'Für gezielte Suchen ist search_objects mit einem einzelnen markanten Wort günstiger.',
    'get_states': 'core_zeit zeigt die letzte ioBroker-Aktualisierung und ihr Alter beim Abruf. '
                  'Das Alter ist keine Garantie für die Frische der Messung.',
}
def discover(hub):
    names=hub.catalog()
    wires={}
    for wire in sorted(names):
        if wire not in getattr(hub,'readonly',set()):
            continue
        name=wire.removeprefix(IO)
        params=hub.schemas[wire]
        if params.get('type')!='object' or 'core_offset' in params.get('properties',{}):
            continue
        wires[name]=wire
    return wires


def project(hub,wires=None):
    if wires is None:
        wires=discover(hub)
    tools=[]
    for name,wire in wires.items():
        params=hub.schemas[wire]
        desc=hub.descriptions[wire]
        if wire.startswith(IO) and name in IO_NOTES and not hasattr(hub,'research'):
            desc=f'{desc} {IO_NOTES[name]}'.strip()
        tools.append(dict(type='function',function=dict(name=name,description=desc,parameters=params)))
    return tools,wires


def offer_cursor(tools,name):
    """Advertise a local cursor only when a response actually needs paging."""
    fn=next(t['function'] for t in tools if t['function']['name']==name)
    schema=fn['parameters']
    cursor=dict(type='integer',minimum=0,
                description='For a fragment, repeat the same arguments with next_core_offset. Zero starts a fresh read.')
    fn['parameters']={**schema,'properties':{**schema.get('properties',{}),'core_offset':cursor}}
