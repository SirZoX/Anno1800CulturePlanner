"""Turns catalog + savegame data into a JSON-ready model with recommendations."""
import collections
import math

PLAYER_OWNER = 0
SESSION_REGIONS = {180023: 'Moderate', 110934: 'Moderate', 180025: 'Colony01'}
MODULE_PREFIX_TYPES = {'culture_01': 'Zoo', 'culture_02': 'Museo', 'C03': 'Jardín botánico', 'Green': 'Zoo', 'Dry': 'Zoo'}
# Assumed map orientation: +z is north, +x is east (flip here if labels look mirrored in game).
NORTH_SIGN, EAST_SIGN = 1, 1
SLOT_TYPES = {100455: 'Zoo', 100454: 'Museo', 111104: 'Jardín botánico'}
COMPASS = ['Este', 'Noreste', 'Norte', 'Noroeste', 'Oeste', 'Suroeste', 'Sur', 'Sureste']
EFFECT_TEXTS = {
    'ResidenceUpgrade/WorkforceModifierInPercent': '+{v}% mano de obra',
    'ResidenceUpgrade/TaxModifierInPercent': '+{v}% impuestos',
    'ResidenceUpgrade/AdditionalHappiness': '+{v} felicidad',
    'ResidenceUpgrade/AdditionalResearch': '+{v} investigación',
    'FactoryUpgrade/ProductivityUpgrade/Value': '+{v}{p} productividad',
    'BuildingUpgrade/MaintenanceUpgrade/Value': '{v}{p} mantenimiento',
    'BuildingUpgrade/WorkforceAmountUpgrade/Value': '{v}{p} trabajadores necesarios',
    'CultureUpgrade/AttractivenessUpgrade/Value': '+{v}{p} atractivo',
    'VisitorHarborUpgrade/SpawnProbabilityFactor/Value': '+{v}{p} llegada de turistas',
    'PassiveTradeGoodGenUpgrade/GenProbability': 'genera mercancía de comercio pasivo ({v}%)',
    'FactoryUpgrade/AdditionalOutput/Item/Amount': 'producción extra x{v}',
    'IncidentInfectableUpgrade/IncidentIllnessIncreaseUpgrade/Value': '{v} riesgo de enfermedad',
    'IncidentInfectableUpgrade/IncidentFireIncreaseUpgrade/Value': '{v} riesgo de incendio',
    'IncidentInfectableUpgrade/IncidentRiotIncreaseUpgrade/Value': '{v} riesgo de disturbios',
    'VehicleUpgrade/ForwardSpeedUpgrade/Value': '+{v}{p} velocidad de barcos',
    'VehicleUpgrade/MaintainanceUpgrade/Value': '{v}{p} mantenimiento de barcos',
    'AttackerUpgrade/BaseDamageUpgrade/Value': '+{v}{p} daño',
    'AttackableUpgrade/MaxHitpointsUpgrade/Value': '+{v}{p} vida máxima',
    'BuildingUpgrade/ResolverUnitMovementSpeedUpgrade/Value': '+{v}{p} velocidad de bomberos/policía/médicos',
    'ModuleOwnerUpgrade/ModuleLimitPercent': '+{v}% límite de módulos',
    'FactoryUpgrade/NeededAreaPercentUpgrade/Value': '{v}% área de cultivo necesaria',
    'InfluenceSourceUpgrade/InfluenceAmounUpgrade/Value': '+{v} influencia',
    'ResidenceUpgrade/GoodConsumptionUpgrade/Item/AmountInPercent': '{v}% consumo de {need}',
}


def direction(pos, bbox):
    """Compass label of pos relative to the island bounding box."""
    if not pos or not bbox:
        return '?'
    cx, cz = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
    hx, hz = max((bbox[2] - bbox[0]) / 2, 1), max((bbox[3] - bbox[1]) / 2, 1)
    dx, dz = EAST_SIGN * (pos[0] - cx) / hx, NORTH_SIGN * (pos[1] - cz) / hz
    if math.hypot(dx, dz) < 0.3:
        return 'Centro'
    return COMPASS[int(round(math.degrees(math.atan2(dz, dx)) / 45)) % 8]


class Planner:
    def __init__(self, catalog, save):
        self.texts = catalog['texts']
        self.items = {int(g): v for g, v in catalog['items'].items()}
        self.sets = {int(g): v for g, v in catalog['sets'].items()}
        self.buffs = {int(g): v for g, v in catalog['buffs'].items()}
        self.pools = {int(g): v for g, v in catalog['pools'].items()}
        self.modules = {int(g): v for g, v in catalog['modules'].items()}
        self.residences = {int(g) for g in catalog['residences']}
        self.setItems = collections.defaultdict(list)
        for guid, item in self.items.items():
            if item['set']:
                self.setItems[item['set']].append(guid)
        self.setType, self.regionSets, self.buildingType = {}, collections.defaultdict(set), {}
        for guid, b in catalog['buildings'].items():
            typeName = self.text(guid)
            self.buildingType[int(guid)] = typeName
            for s in b['sets']:
                self.setType.setdefault(s, typeName)
                for region in (b['region'] or '').split(';'):
                    self.regionSets[(region, typeName)].add(s)
        self.targetCache = {}
        self.islands = self.loadIslands(save)

    # ---------- helpers ----------
    def text(self, guid, fallback=None):
        return self.texts.get(str(guid)) or fallback or str(guid)

    def itemName(self, guid):
        return self.text(guid, self.items[guid]['name'])

    def setName(self, guid):
        return self.text(guid, self.sets[guid]['name']).title() if guid in self.sets else ''

    def itemType(self, guid):
        item = self.items[guid]
        if item['set'] in self.setType:
            return self.setType[item['set']]
        moduleName = self.modules.get(item['module'], {}).get('name', '')
        for prefix, typeName in MODULE_PREFIX_TYPES.items():
            if moduleName.startswith(prefix):
                return typeName
        return 'Otro'

    def slotOf(self, guid):
        return self.modules.get(self.items[guid]['module'], {}).get('slot', 0)

    def slotName(self, slot):
        return {100455: 'recinto de zoo', 100454: 'sala de museo', 111104: 'parcela de jardín', 113452: 'pabellón de música'}.get(slot, 'módulo')

    def expandTargets(self, guids, seen=None):
        seen = set() if seen is None else seen
        out = set()
        for g in guids:
            if g not in seen:
                seen.add(g)
                out |= self.expandTargets(self.pools[g], seen) if g in self.pools else {g}
        return out

    def buffFor(self, setGuid, region):
        s = self.sets[setGuid]
        return s['regionBuffs'].get(region) or s['buff']

    def relevance(self, island, setGuid):
        buffGuid = self.buffFor(setGuid, island['region'])
        if buffGuid not in self.buffs:
            return 0
        if buffGuid not in self.targetCache:
            self.targetCache[buffGuid] = self.expandTargets(self.buffs[buffGuid]['targets'])
        targets = self.targetCache[buffGuid]
        return sum(n for g, n in island['objects'].items() if g in targets)

    def describeBuff(self, buffGuid):
        buff = self.buffs.get(buffGuid)
        if not buff:
            return '?', ''
        effects = buff['effects']
        need = self.text(effects.get('ResidenceUpgrade/GoodConsumptionUpgrade/Item/ProvidedNeed'), '?')
        parts = []
        for key, value in effects.items():
            if key in EFFECT_TEXTS:
                percent = '%' if effects.get(key.rsplit('/', 1)[0] + '/Percental') == '1' else ''
                parts.append(EFFECT_TEXTS[key].format(v=value, p=percent, need=need))
        return '; '.join(parts) or '?', ', '.join(self.text(t) for t in buff['targets'])

    def canHost(self, island, typeName, setGuid=None):
        if setGuid:
            return setGuid in self.regionSets.get((island['region'], typeName), set())
        return any(r == island['region'] and t == typeName for r, t in self.regionSets)

    # ---------- loading ----------
    def loadIslands(self, save):
        islands = []
        for session in save['sessions']:
            region = SESSION_REGIONS.get(session['session'])
            for areaId, info in session['areaInfo'].items():
                area = session['areas'].get(areaId)
                if info.get('owner') != PLAYER_OWNER or not area or not (region or area['modules'] or area['stored']):
                    continue
                island = {'id': len(islands), 'name': info.get('cityName') or self.text(info.get('cityNameGuid'), 'Isla %d' % areaId), 'session': self.text(session['session']),
                          'region': region, 'objects': area['objects'], 'bbox': area['bbox'], 'stored': area['stored'],
                          'residents': sum(n for g, n in area['objects'].items() if g in self.residences), 'buildings': []}
                for b in area['buildings']:
                    island['buildings'].append({'key': '%d-%d' % (island['id'], len(island['buildings'])), 'type': self.buildingType[b['guid']], 'pos': b['pos'], 'direction': direction(b['pos'], area['bbox']), 'items': [], 'free': collections.Counter()})
                self.labelBuildings(island)
                for e in area.get('emptySlots', []):
                    self.nearestBuilding(island, SLOT_TYPES.get(e['guid'], ''), e['pos'])['free'][e['guid']] += 1
                for m in area['modules']:
                    for item in m['items']:
                        self.nearestBuilding(island, self.itemType(item), m['pos'])['items'].append(item)
                islands.append(island)
        return islands

    @staticmethod
    def labelBuildings(island):
        counts = collections.Counter(b['type'] for b in island['buildings'])
        for b in island['buildings']:
            b['label'] = '%s (%s)' % (b['type'], b['direction']) if counts[b['type']] > 1 else b['type']
            b['fullLabel'] = '%s · %s' % (island['name'], b['label'])

    @staticmethod
    def nearestBuilding(island, typeName, pos):
        same = [b for b in island['buildings'] if b['type'] == typeName] or island['buildings']
        if not same:
            orphan = {'key': '%d-x' % island['id'], 'type': typeName, 'pos': None, 'direction': '?', 'items': [], 'free': collections.Counter(), 'label': typeName + ' (?)', 'fullLabel': island['name'] + ' · ' + typeName}
            island['buildings'].append(orphan)
            return orphan
        return min(same, key=lambda b: math.dist(b['pos'], pos) if b['pos'] and pos else 0)

    # ---------- analysis ----------
    def allBuildings(self):
        return [(isl, b) for isl in self.islands for b in isl['buildings']]

    def inventory(self):
        """Every owned item instance: (item, island, building or None)."""
        inv = []
        for isl, b in self.allBuildings():
            inv += [(i, isl, b) for i in b['items']]
        for isl in self.islands:
            inv += [(i, isl, None) for i in isl['stored']]
        return inv

    @staticmethod
    def where(isl, b):
        return '%s · %s' % (isl['name'], b['label'] if b else 'almacén')

    def hosts(self, setGuid):
        """Existing buildings plus islands that could build one, for a set."""
        typeName = self.setType.get(setGuid)
        out = []
        for isl in self.islands:
            if not self.canHost(isl, typeName, setGuid):
                continue
            existing = [b for b in isl['buildings'] if b['type'] == typeName]
            out += [(isl, b) for b in existing] or [(isl, None)]
        return out

    def analyseSet(self, setGuid, inv):
        members = self.setItems[setGuid]
        owned = collections.Counter(i for i, _, _ in inv if i in members)
        complete = [(isl, b) for isl, b in self.allBuildings() if all(m in b['items'] for m in members)]
        copies = min(owned[m] for m in members)
        hostScores = []
        for isl, b in self.hosts(setGuid):
            have = sum(1 for m in members if b and m in b['items'])
            hostScores.append({'island': isl, 'building': b, 'have': have, 'relevance': self.relevance(isl, setGuid)})
        hostScores.sort(key=lambda h: (h['relevance'], h['have'], h['building'] is not None), reverse=True)
        buffGuid = self.buffFor(setGuid, hostScores[0]['island']['region'] if hostScores else None)
        effect, targets = self.describeBuff(buffGuid)
        return {'members': members, 'owned': owned, 'complete': complete, 'copies': copies, 'hosts': hostScores, 'effect': effect, 'targets': targets}

    def planCopies(self, setGuid, info, pool):
        """Assign spare pieces to build extra copies of a set; consumes from pool."""
        plans = []
        completeKeys = {b['key'] for _, b in info['complete']}
        candidates = [h for h in info['hosts'] if not (h['building'] and h['building']['key'] in completeKeys)]
        candidates.sort(key=lambda h: (h['have'], h['relevance']), reverse=True)
        for h in candidates[:max(info['copies'] - len(info['complete']), 0)]:
            moves = []
            for m in info['members']:
                if h['building'] and m in h['building']['items']:
                    continue
                src = self.take(pool, m, avoid=h['building'])
                moves.append({'item': self.itemName(m), 'from': src})
            plans.append({'target': h['building']['fullLabel'] if h['building'] else '%s (construir %s)' % (h['island']['name'], self.setType.get(setGuid)), 'relevance': h['relevance'], 'moves': moves})
        return plans

    @staticmethod
    def take(pool, item, avoid=None):
        for k, (i, isl, b, label) in enumerate(pool):
            if i == item and b is None:
                return pool.pop(k)[3]
        for k, (i, isl, b, label) in enumerate(pool):
            if i == item and b is not avoid:
                return pool.pop(k)[3]
        return '?'

    def spareAdvice(self, inv, setInfos):
        """Recommend a destination for every stored item and every duplicate inside the same building."""
        advice = []
        seen = collections.Counter()
        for i, isl, b in inv:
            key = (i, b['key'] if b else None)
            seen[key] += 1
            if b is not None and seen[key] == 1:
                continue
            advice.append({'item': self.itemName(i), 'type': self.itemType(i), 'set': self.setName(self.items[i]['set']), 'attractiveness': self.items[i]['attractiveness'], 'from': self.where(isl, b), **self.bestPlace(i, setInfos)})
        return advice

    def bestPlace(self, item, setInfos):
        data = self.items[item]
        setGuid = data['set']
        if setGuid in setInfos:
            info = setInfos[setGuid]
            options = [h for h in info['hosts'] if h['building'] and item not in h['building']['items']]
            if options:
                best = max(options, key=lambda h: (h['building'] is not None, h['have'], h['relevance']))
                target = best['building']['fullLabel'] if best['building'] else '%s (construir %s)' % (best['island']['name'], self.setType.get(setGuid))
                return {'to': target, 'reason': 'avanza la colección %s (%d/%d piezas allí; bonus afectaría a %d edificios)' % (self.setName(setGuid), best['have'], len(info['members']), best['relevance'])}
        if data['boostSet']:
            boosted = self.setItems[data['boostSet']]
            options = [(isl, b) for isl, b in self.allBuildings() if b['type'] == self.itemType(item)]
            if options:
                isl, b = max(options, key=lambda o: sum(self.items[i]['attractiveness'] for i in o[1]['items'] if i in boosted))
                return {'to': b['fullLabel'], 'reason': '+%d%% de atractivo a las piezas de %s' % (data['boostPercent'], self.setName(data['boostSet']))}
        typeName = self.itemType(item)
        options = [(isl, b) for isl, b in self.allBuildings() if b['type'] == typeName and item not in b['items']]
        if options:
            isl, b = max(options, key=lambda o: o[0]['residents'])
            return {'to': b['fullLabel'], 'reason': '+%d atractivo en una isla donde aún no está expuesto' % data['attractiveness']}
        return {'to': 'Dejarlo donde está', 'reason': 'todos tus %s ya lo tienen; sigue sumando +%d atractivo. Solo rendiría más con un %s nuevo en otra isla' % (typeName, data['attractiveness'], typeName)}

    def model(self, savePath):
        inv = self.inventory()
        relevantSets = sorted({self.items[i]['set'] for i, _, _ in inv if self.items[i]['set'] in self.sets}, key=self.setName)
        setInfos = {s: self.analyseSet(s, inv) for s in relevantSets}
        pool = [(i, isl, b, self.where(isl, b)) for i, isl, b in inv]
        locations = collections.defaultdict(list)
        for i, isl, b in inv:
            locations[i].append(self.where(isl, b))
        sets = []
        for s in relevantSets:
            info = setInfos[s]
            status = 'activa' if info['complete'] else ('completable' if info['copies'] > 0 else 'parcial')
            sets.append({
                'name': self.setName(s), 'type': self.setType.get(s, '?'), 'size': len(info['members']), 'status': status,
                'effect': info['effect'], 'targets': info['targets'],
                'activeIn': [b['fullLabel'] for _, b in info['complete']],
                'extraCopies': max(info['copies'] - len(info['complete']), 0),
                'plans': self.planCopies(s, info, pool),
                'pieces': [{'name': self.itemName(m), 'owned': info['owned'][m], 'locations': locations[m]} for m in info['members']],
                'hosts': [{'label': h['building']['fullLabel'] if h['building'] else '%s (sin %s)' % (h['island']['name'], self.setType.get(s)), 'have': h['have'], 'relevance': h['relevance']} for h in info['hosts'][:5]],
            })
        islands = []
        for isl in self.islands:
            if not (isl['buildings'] or isl['stored']):
                continue
            islands.append({'name': isl['name'], 'session': isl['session'], 'residents': isl['residents'],
                            'stored': [self.itemName(i) for i in isl['stored']],
                            'buildings': [{'label': b['label'], 'free': sum(b['free'].values()), 'direction': b['direction'], 'pos': b['pos'], 'attractiveness': sum(self.items[i]['attractiveness'] for i in b['items']),
                                           'items': [{'name': self.itemName(i), 'set': self.setName(self.items[i]['set']), 'attractiveness': self.items[i]['attractiveness']} for i in b['items']]} for b in isl['buildings']]})
        import orders
        return {'save': savePath, 'islands': islands, 'sets': sets, 'spares': self.spareAdvice(inv, setInfos), 'orders': orders.buildOrders(self, setInfos),
                'candidateIslands': [{'name': i['name'], 'session': i['session'], 'residents': i['residents']} for i in self.islands if i['region']]}
