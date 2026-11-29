"""Simulates item moves on a copy of the culture state and emits an ordered list of executable orders.

Priorities: 1) complete collections, 2) place stored items in free slots or swap out weaker items,
3) suggest building new modules for items that still have no place.
"""
import collections


class State:
    def __init__(self, p):
        self.p = p
        self.buildings = []  # {'island', 'b', 'items': list, 'free': Counter}
        self.storage = {}    # island name -> list of items
        for isl in p.islands:
            self.storage[isl['name']] = list(isl['stored'])
            for b in isl['buildings']:
                self.buildings.append({'island': isl, 'b': b, 'items': list(b['items']), 'free': collections.Counter(b['free'])})

    def label(self, entry):
        return '%s de %s' % (entry['b']['label'], entry['island']['name'])

    def ofType(self, typeName):
        return [e for e in self.buildings if e['b']['type'] == typeName]

    def protectedSets(self, entry):
        """Sets complete in this building: their pieces must not be removed."""
        return {s for s, members in self.p.setItems.items() if all(m in entry['items'] for m in members)}


def buildOrders(p, setInfos):
    st, orders = State(p), []
    attr = lambda i: p.items[i]['attractiveness']

    def add(kind, text, reason, gain=0):
        orders.append({'n': len(orders) + 1, 'kind': kind, 'text': text, 'reason': reason, 'gain': gain})

    def evictCandidate(entry, slot, keepSet=None, maxAttr=None, onlyExpendable=False):
        """Weakest removable item of a slot type in a building, or None.
        Duplicates and items without a collection go first; onlyExpendable forbids unique collection pieces."""
        protected = st.protectedSets(entry) | ({keepSet} if keepSet else set())
        counts = collections.Counter(entry['items'])
        expendable = lambda i: counts[i] > 1 or not p.items[i]['set']
        options = [i for i in entry['items'] if p.slotOf(i) == slot and p.items[i]['set'] not in protected and (maxAttr is None or attr(i) < maxAttr) and (expendable(i) or not onlyExpendable)]
        if not options:
            return None
        return min(options, key=lambda i: (not expendable(i), attr(i), setProgress(entry, i)))

    def setProgress(entry, item):
        setGuid = p.items[item]['set']
        return sum(1 for m in p.setItems.get(setGuid, []) if m in entry['items']) if setGuid else 0

    def place(item, entry, fromText, kind, reason, keepSet=None):
        """Put item into entry, freeing or building a slot if needed. Returns False if impossible."""
        slot = p.slotOf(item)
        if entry['free'][slot] > 0:
            entry['free'][slot] -= 1
        else:
            victim = evictCandidate(entry, slot, keepSet=keepSet)
            if victim is None:
                add('construir', 'Construye un %s en %s' % (p.slotName(slot), st.label(entry)), 'hace falta un hueco para %s' % p.itemName(item))
            else:
                entry['items'].remove(victim)
                st.storage[entry['island']['name']].append(victim)
                add('retirar', 'Retira %s de %s al almacén de %s' % (p.itemName(victim), st.label(entry), entry['island']['name']), 'deja hueco para %s' % p.itemName(item), -attr(victim))
        entry['items'].append(item)
        add(kind, 'Mueve %s desde %s a %s' % (p.itemName(item), fromText, st.label(entry)), reason, attr(item))
        return True

    def takeFrom(item, avoid):
        """Remove an item from storage or from a building (duplicates first). Returns a source label."""
        for island, items in st.storage.items():
            if item in items:
                items.remove(item)
                return 'el almacén de %s' % island
        sources = [e for e in st.buildings if e is not avoid and item in e['items'] and p.items[item]['set'] not in st.protectedSets(e)]
        if not sources:
            return None
        src = max(sources, key=lambda e: e['items'].count(item))
        src['items'].remove(item)
        src['free'][p.slotOf(item)] += 1
        return st.label(src)

    # 1) Complete collections where enough pieces exist.
    for setGuid, info in sorted(setInfos.items(), key=lambda kv: -max([h['relevance'] for h in kv[1]['hosts']] or [0])):
        extra = info['copies'] - len(info['complete'])
        typeName = p.setType.get(setGuid)
        for _ in range(max(extra, 0)):
            targets = [e for e in st.ofType(typeName) if setGuid not in st.protectedSets(e) and p.canHost(e['island'], typeName, setGuid)]
            if not targets:
                best = info['hosts'][0]['island']['name'] if info['hosts'] else '?'
                add('construir', 'Construye un %s en %s' % (typeName, best), 'para montar otra copia de %s' % p.setName(setGuid))
                break
            target = max(targets, key=lambda e: (sum(1 for m in info['members'] if m in e['items']), p.relevance(e['island'], setGuid)))
            effect = info['effect']
            for m in info['members']:
                if m in target['items']:
                    continue
                src = takeFrom(m, target)
                if src:
                    place(m, target, src, 'completar', 'completa %s → %s' % (p.setName(setGuid), effect), keepSet=setGuid)

    # 2) Stored items: place in free slots or swap out weaker pieces.
    stored = [(i, island) for island, items in st.storage.items() for i in items]
    for item, island in sorted(stored, key=lambda x: -attr(x[0])):
        if item not in st.storage[island]:
            continue
        slot, best = p.slotOf(item), None
        for e in st.ofType(p.itemType(item)) or st.buildings:
            if e['free'][slot] > 0:
                gain, victim = attr(item), None
            else:
                victim = evictCandidate(e, slot, maxAttr=attr(item), onlyExpendable=True)
                if victim is None:
                    continue
                gain = attr(item) - attr(victim)
            score = (gain, setProgress(e, item) if item not in e['items'] else 0, item not in e['items'])
            if gain > 0 and (best is None or score > best[0]):
                best = (score, e)
        if best:
            st.storage[island].remove(item)
            setGuid = p.items[item]['set']
            reason = '+%d atractivo neto en %s' % (best[0][0], best[1]['island']['name']) + (' y avanza %s' % p.setName(setGuid) if setGuid and best[0][1] else '')
            if best[1]['island']['name'] != island:
                reason += ' · requiere transporte en barco'
            target = best[1]
            slot = p.slotOf(item)
            if target['free'][slot] > 0:
                target['free'][slot] -= 1
            else:
                victim = evictCandidate(target, slot, maxAttr=attr(item), onlyExpendable=True)
                target['items'].remove(victim)
                st.storage[target['island']['name']].append(victim)
                add('retirar', 'Retira %s de %s al almacén de %s' % (p.itemName(victim), st.label(target), target['island']['name']), 'deja hueco para %s, que da más atractivo' % p.itemName(item), -attr(victim))
            target['items'].append(item)
            add('colocar', 'Mueve %s desde el almacén de %s a %s' % (p.itemName(item), island, st.label(target)), reason, attr(item))

    # 3) What is still in storage needs new modules.
    pending = collections.defaultdict(list)
    for island, items in st.storage.items():
        for i in items:
            candidates = st.ofType(p.itemType(i)) or [e for e in st.buildings if e['island']['name'] == island]
            target = max(candidates, key=lambda e: setProgress(e, i)) if candidates else None
            pending[(st.label(target) if target else 'la isla %s' % island, p.slotName(p.slotOf(i)))].append('%s (+%d, almacén de %s)' % (p.itemName(i), attr(i), island))
    for (where, slotName), names in pending.items():
        add('construir', 'Construye %d × %s en %s para exponer: %s' % (len(names), slotName, where, ', '.join(names)), 'son piezas que ahora no aportan nada', 0)
    return orders
