"""Production tab: goods balance plus placement of specialists in trade unions, town halls and harbour offices."""
import collections
import math

import gameData
import planner as culture

DEFAULT_SIZE = (3, 3)
EDGE_MARGIN = 2  # tiles: footprints and radius origin are approximate, buildings this close to the edge are flagged
NEED_BOOST = 4  # a product with 100% deficit makes extra supply worth 5x
COVERAGE_VALUE = 0.01  # value per affected building for effects that are not measured in goods
MIN_SWAP_GAIN = 0.5  # minimum value gain to justify replacing or moving a placed specialist
MAX_ORDERS = 80
STOPPED = 0.05  # factories below this productivity are considered stopped
ALLOCATION_NAMES = {'GuildHouse': 'Sindicato', 'TownHall': 'Ayuntamiento', 'HarborOffice': 'Capitanía de puerto'}
EXTRA_TEXTS = {'FactoryUpgrade/AddedFertility': 'añade fertilidad: {t}', 'BuildingUpgrade/ReplacingWorkforce': 'trabajadores de tipo {t}'}
MINOR_EFFECTS = ('IncidentInfectableUpgrade', 'CultureUpgrade')  # side effects that never make a specialist worth keeping
SKIP_EFFECTS = ('FactoryUpgrade/ProductivityUpgrade', 'FactoryUpgrade/AdditionalOutput', 'FactoryUpgrade/ReplaceInputs', 'FactoryUpgrade/InputAmountUpgrade', 'ResidenceUpgrade/GoodConsumptionUpgrade')


def intKeys(d):
    return {int(k): v for k, v in d.items()}


def trackedGuids(catalog):
    """Object GUIDs the save reader must keep: every specialist target, holders and residences."""
    pools = intKeys(catalog['pools'])
    targets = gameData.expandPools({t for s in catalog['specialists'].values() for t in s['targets']}, pools)
    return targets | {int(g) for g in catalog['holders']} | {int(g) for g in catalog['residences']}


def footprintGap(a, b):
    """Distance in tiles between two footprints (cx, cz, halfW, halfD); 0 when they touch or overlap."""
    return math.hypot(max(0, abs(a[0] - b[0]) - a[2] - b[2]), max(0, abs(a[1] - b[1]) - a[3] - b[3]))


def fmt(v):
    return ('%.1f' % v).replace('.', ',')


class ProductionPlanner:
    def __init__(self, catalog, save):
        self.texts = catalog['texts']
        self.factories = intKeys(catalog['factories'])
        self.specs = intKeys(catalog['specialists'])
        self.holderTypes = intKeys(catalog['holders'])
        self.residences = intKeys(catalog['residences'])
        self.populations = {int(k): intKeys(v) for k, v in catalog['populations'].items()}
        self.footprints = intKeys(catalog['footprints'])
        pools = intKeys(catalog['pools'])
        self.targetsOf = {g: gameData.expandPools(s['targets'], pools) for g, s in self.specs.items()}
        self.islands = self.loadIslands(save)
        self.generation, self.consumption, self.stock = self.globalBalance()
        self.affectedCache, self.valueCache = {}, {}

    def text(self, guid, fallback=None):
        return self.texts.get(str(guid)) or fallback or str(guid)

    def specName(self, guid):
        return self.text(guid, self.specs[guid]['name'])

    # ---------- loading ----------
    def loadIslands(self, save):
        islands = []
        for session in save['sessions']:
            for areaId, info in session['areaInfo'].items():
                area = session['areas'].get(areaId)
                if info.get('owner') != culture.PLAYER_OWNER or not area:
                    continue
                island = {'id': len(islands), 'name': info.get('cityName') or self.text(info.get('cityNameGuid'), 'Isla %d' % areaId), 'session': self.text(session['session']),
                          'economy': save['economy'].get(areaId, {}), 'stored': list(area['storedSpecialists']), 'objects': [], 'buildings': [], 'needWeights': {}}
                for obj in area['tracked']:
                    obj = dict(obj, rect=self.rect(obj))
                    island['objects'].append(obj)
                    holder = self.holderTypes.get(obj['guid'])
                    if holder:
                        island['buildings'].append({'key': '%d-%d' % (island['id'], len(island['buildings'])), 'island': island, 'guid': obj['guid'], 'type': self.text(obj['guid'], ALLOCATION_NAMES.get(holder['allocation'])),
                                                    'allocation': holder['allocation'], 'radius': holder['radius'], 'sockets': holder['sockets'], 'rect': obj['rect'], 'pos': obj['pos'],
                                                    'direction': culture.direction(obj['pos'], area['bbox']), 'items': [s for s in obj['specialists'] if s in self.specs]})
                culture.Planner.labelBuildings(island)
                if island['buildings'] or island['stored'] or island['economy']:
                    islands.append(island)
        return islands

    def rect(self, obj):
        w, d = self.footprints.get(obj['guid'], DEFAULT_SIZE)
        if abs(math.sin(obj['dir'])) > 0.7:
            w, d = d, w
        return obj['pos'][0], obj['pos'][1], w / 2, d / 2

    def holders(self):
        return [b for isl in self.islands for b in isl['buildings']]

    # ---------- economy ----------
    def globalBalance(self):
        gen, cons, stock = collections.Counter(), collections.Counter(), collections.Counter()
        for isl in self.islands:
            gen.update(isl['economy'].get('generation', {}))
            cons.update(isl['economy'].get('consumption', {}))
            stock.update(isl['economy'].get('stock', {}))
        return gen, cons, stock

    def deficitRatio(self, product):
        c = self.consumption[product]
        return max(0.0, c - self.generation[product]) / c if c > 0 else 0.0

    def weight(self, product):
        """Value of +1 unit/min: share of the economy of that product, boosted when it is in deficit."""
        scale = max(self.generation[product], self.consumption[product], 1.0)
        return 100 / scale * (1 + NEED_BOOST * self.deficitRatio(product))

    def needWeight(self, island, need):
        """Sum of residents x per-resident consumption of a need on the island (to split the island consumption among houses)."""
        if need not in island['needWeights']:
            island['needWeights'][need] = sum(o['residents'] * self.populations.get(self.residences[o['guid']]['level'], {}).get(need, 0) for o in island['objects'] if o['guid'] in self.residences)
        return island['needWeights'][need]

    # ---------- effects ----------
    def objectDelta(self, spec, obj, island):
        """Goods per minute gained (+) or newly needed (-) on one affected building."""
        delta = collections.Counter()
        factory = self.factories.get(obj['guid'])
        if factory and (obj['productivity'] is None or obj['productivity'] > STOPPED):
            perMin = 60 / factory['cycle']
            inputs = dict((p, a) for p, a in factory['inputs'])
            for product, amount in factory['outputs']:
                delta[product] += perMin * amount * spec['productivity'] / 100
            for product, cycles, amount in spec['additionalOutput']:
                product = product or (factory['outputs'][0][0] if factory['outputs'] else 0)
                if product:
                    delta[product] += perMin * amount / max(cycles, 1)
            for old, new in spec['replaceInputs']:
                if old in inputs:
                    delta[old] += perMin * inputs[old]
                    if new:
                        delta[new] -= perMin * inputs[old]
            for product, amount in spec['inputAmount']:
                if product in inputs and amount < 0:
                    delta[product] += perMin * min(-amount, inputs[product])
        residence = self.residences.get(obj['guid'])
        if residence and obj['residents']:
            for need, percent in spec['goodConsumption']:
                total = self.needWeight(island, need)
                share = obj['residents'] * self.populations.get(residence['level'], {}).get(need, 0)
                if percent < 0 and total and share:
                    delta[need] += island['economy'].get('consumption', {}).get(need, 0) * share / total * -percent / 100
        return +delta

    def affected(self, specGuid, holder):
        """[(objIndex, value, delta, onEdge)] for the buildings a specialist would affect from a holder."""
        key = (specGuid, holder['key'])
        if key not in self.affectedCache:
            spec, island, targets, out = self.specs[specGuid], holder['island'], self.targetsOf[specGuid], []
            for i, obj in enumerate(island['objects']):
                if obj['guid'] not in targets:
                    continue
                gap = footprintGap(holder['rect'], obj['rect'])
                if gap > holder['radius'] + EDGE_MARGIN:
                    continue
                onEdge = abs(gap - holder['radius']) <= EDGE_MARGIN
                if gap <= holder['radius']:
                    delta = self.objectDelta(spec, obj, island)
                    value = sum(v * self.weight(p) for p, v in delta.items()) if delta else 0
                    out.append((i, value + COVERAGE_VALUE, delta, onEdge))
                elif onEdge:
                    out.append((i, 0, collections.Counter(), True))
            self.affectedCache[key] = out
        return self.affectedCache[key]

    # ---------- placement ----------
    def cover(self, specGuid, holder, sign):
        islandId = holder['island']['id']
        for i, value, _, _ in self.affected(specGuid, holder):
            if value:
                self.coverage[(specGuid, islandId, i)] += sign

    def marginal(self, specGuid, holder, exclude=None, explain=False):
        """Value the specialist adds at holder, ignoring buildings already covered by the same specialist elsewhere."""
        islandId = holder['island']['id']
        excluded = {i for i, v, _, _ in self.affected(specGuid, exclude) if v} if exclude else set()
        total, delta, count, edge = 0.0, collections.Counter(), 0, 0
        for i, value, objDelta, onEdge in self.affected(specGuid, holder):
            edge += onEdge
            if not value or self.coverage[(specGuid, islandId, i)] - (i in excluded) > 0:
                continue
            total += value
            count += 1
            if explain:
                delta.update(objDelta)
        return (total, delta, count, edge) if explain else total

    def hasUnmeasuredEffects(self, specGuid):
        """True when the specialist does something valuable that is not measured in goods (workforce, maintenance, happiness...)."""
        return any(not k.startswith(SKIP_EFFECTS + MINOR_EFFECTS) and not k.endswith('Percental') for k in self.specs[specGuid]['effects'])

    def lose(self, specGuid, holder):
        return self.marginal(specGuid, holder, exclude=holder)

    def resetCoverage(self):
        self.coverage = collections.Counter()
        for h in self.holders():
            for s in h['items']:
                self.cover(s, h, 1)

    def plan(self):
        holders = self.holders()
        pool = [(s, isl) for isl in self.islands for s in isl['stored'] if s in self.specs]
        orders = []
        while len(orders) < MAX_ORDERS:
            best = None
            poolSpecs = {}
            for s, isl in pool:
                poolSpecs.setdefault(s, isl)
            for h in holders:
                compatible = [s for s in poolSpecs if self.specs[s]['allocation'] == h['allocation'] and s not in h['items']]
                if len(h['items']) < h['sockets']:
                    for s in compatible:
                        gain = self.marginal(s, h)
                        if gain > COVERAGE_VALUE / 2 and (best is None or gain > best[0]):
                            best = (gain, 'colocar', s, h, None)
                    for src in holders:
                        if src is h or src['allocation'] != h['allocation']:
                            continue
                        for t in src['items']:
                            if t not in h['items']:
                                gain = self.marginal(t, h, exclude=src) - self.lose(t, src)
                                if gain > MIN_SWAP_GAIN and (best is None or gain > best[0]):
                                    best = (gain, 'mover', t, h, src)
                else:
                    for t in h['items']:
                        loss = self.lose(t, h)
                        if loss and self.hasUnmeasuredEffects(t):
                            continue  # never replace a specialist that is doing something we cannot measure
                        for s in compatible:
                            gain = self.marginal(s, h) - loss
                            if s != t and gain > MIN_SWAP_GAIN and (best is None or gain > best[0]):
                                best = (gain, 'cambiar', s, h, t)
            if not best:
                break
            orders.append(self.apply(best, pool))
        for n, o in enumerate(orders, 1):
            o['n'] = n
        return orders

    def apply(self, action, pool):
        gain, kind, spec, h, other = action
        _, delta, count, edge = self.marginal(spec, h, exclude=other if kind == 'mover' else None, explain=True)
        where = self.placeText(h, other if kind == 'cambiar' else None)
        if kind == 'colocar':
            src = next(((s, i) for s, i in pool if s == spec and i is h['island']), None) or next((s, i) for s, i in pool if s == spec)
            pool.remove(src)
            text = 'Colocar %s en %s' % (self.specName(spec), where)
            origin = 'almacén de ' + src[1]['name']
        elif kind == 'cambiar':
            src = next(((s, i) for s, i in pool if s == spec and i is h['island']), None) or next((s, i) for s, i in pool if s == spec)
            pool.remove(src)
            self.cover(other, h, -1)
            h['items'].remove(other)
            pool.append((other, h['island']))
            text = 'Cambiar %s por %s en %s' % (self.specName(other), self.specName(spec), where)
            origin = 'almacén de ' + src[1]['name']
        else:
            origin = self.placeText(other, spec)
            self.cover(spec, other, -1)
            other['items'].remove(spec)
            text = 'Mover %s de %s a %s' % (self.specName(spec), origin, where)
        h['items'].append(spec)
        self.cover(spec, h, 1)
        reason = '%s · %d edificios en radio%s · desde %s' % (self.deltaText(delta) or self.describe(spec), count, ' (%d en el borde)' % edge if edge else '', origin)
        return {'kind': kind, 'text': text, 'reason': reason, 'gain': round(gain, 1)}

    # ---------- texts ----------
    def placeText(self, h, skip=None):
        """Holder label plus the specialists already in it, so it can be told apart from its neighbours in game."""
        others = list(h['items'])
        if skip in others:
            others.remove(skip)
        return '%s (%s)' % (h['fullLabel'], 'con ' + '; '.join(self.specName(s) for s in others) if others else 'vacío')

    def deltaText(self, delta, limit=3):
        parts = []
        for product, v in sorted(delta.items(), key=lambda kv: -abs(kv[1]))[:limit]:
            ratio = self.deficitRatio(product)
            parts.append('%s%s %s/min%s' % ('+' if v > 0 else '', fmt(v), self.text(product), ' (déficit %d%%)' % round(100 * ratio) if ratio > 0.01 else ''))
        return ', '.join(parts)

    def describe(self, specGuid):
        spec, parts = self.specs[specGuid], []
        if spec['productivity']:
            parts.append('%+d%% productividad' % spec['productivity'])
        for product, cycles, amount in spec['additionalOutput']:
            parts.append('+%s %s cada %d ciclos' % (fmt(amount).replace(',0', ''), self.text(product) if product else 'producto', cycles))
        for old, new in spec['replaceInputs']:
            parts.append('sustituye %s por %s' % (self.text(old), self.text(new)) if new else 'no necesita %s' % self.text(old))
        for product, amount in spec['inputAmount']:
            parts.append('%s %s por ciclo' % (fmt(amount).replace(',0', ''), self.text(product)))
        for need, percent in spec['goodConsumption']:
            parts.append('%d%% consumo de %s' % (percent, self.text(need)))
        effects = spec['effects']
        for key, value in effects.items():
            if key.startswith(SKIP_EFFECTS):
                continue
            if key in EXTRA_TEXTS:
                parts.append(EXTRA_TEXTS[key].format(t=self.text(value)))
            elif key in culture.EFFECT_TEXTS:
                percent = '%' if effects.get(key.rsplit('/', 1)[0] + '/Percental') == '1' else ''
                parts.append(culture.EFFECT_TEXTS[key].format(v=value, p=percent, need=''))
        return '; '.join(parts).replace('+-', '-') or 'efecto no medible'

    def targetsText(self, specGuid):
        names = [self.text(t) for t in self.specs[specGuid]['targets']]
        return ', '.join(names[:4]) + (' y %d más' % (len(names) - 4) if len(names) > 4 else '')

    # ---------- model ----------
    def balanceRows(self):
        rows = []
        for p in set(self.generation) | set(self.consumption):
            g, c = self.generation[p], self.consumption[p]
            if p and (g > 0.01 or c > 0.01):
                worst = min(self.islands, key=lambda i: i['economy'].get('generation', {}).get(p, 0) - i['economy'].get('consumption', {}).get(p, 0))
                local = worst['economy'].get('generation', {}).get(p, 0) - worst['economy'].get('consumption', {}).get(p, 0)
                rows.append({'product': self.text(p), 'generation': round(g, 2), 'consumption': round(c, 2), 'net': round(g - c, 2), 'coverage': round(100 * g / c) if c else None,
                             'stock': self.stock[p], 'worstIsland': worst['name'] if local < -0.01 else ''})
        rows.sort(key=lambda r: (r['net'] / max(r['consumption'], r['generation'], 1)))
        return rows

    def holderRows(self):
        islands = []
        for isl in self.islands:
            if not isl['buildings']:
                continue
            buildings = []
            for h in isl['buildings']:
                items = []
                for s in h['items']:
                    value, delta, count, edge = self.marginal(s, h, exclude=h, explain=True)
                    status = 'ok' if count else ('duplicado' if any(v for _, v, _, _ in self.affected(s, h)) else 'sin efecto')
                    items.append({'name': self.specName(s), 'effect': self.describe(s), 'gain': self.deltaText(delta), 'count': count, 'edge': edge, 'value': round(value, 1), 'status': status})
                buildings.append({'label': h['label'], 'direction': h['direction'], 'pos': h['pos'], 'radius': h['radius'], 'free': h['sockets'] - len(h['items']), 'items': items})
            islands.append({'name': isl['name'], 'session': isl['session'], 'buildings': buildings})
        return islands

    def storedRows(self):
        rows = []
        for isl in self.islands:
            for s in isl['stored']:
                if s not in self.specs:
                    continue
                options = [(self.marginal(s, h), h) for h in self.holders() if h['allocation'] == self.specs[s]['allocation']]
                value, h = max(options, key=lambda o: o[0], default=(0, None))
                rows.append({'name': self.specName(s), 'island': isl['name'], 'holder': ALLOCATION_NAMES.get(self.specs[s]['allocation'], self.specs[s]['allocation']), 'effect': self.describe(s),
                             'targets': self.targetsText(s), 'best': h['fullLabel'] if h and value > COVERAGE_VALUE / 2 else '', 'value': round(value, 1)})
        rows.sort(key=lambda r: -r['value'])
        return rows

    def model(self):
        self.resetCoverage()
        before = self.holderRows()
        stored = self.storedRows()
        orders = self.plan()
        placed = sum(len(b['items']) for i in before for b in i['buildings'])
        useless = sum(1 for i in before for b in i['buildings'] for it in b['items'] if it['status'] != 'ok')
        free = sum(b['free'] for i in before for b in i['buildings'])
        balance = self.balanceRows()
        return {'orders': orders, 'holders': before, 'stored': stored, 'balance': balance,
                'stats': {'placed': placed, 'stored': len(stored), 'free': free, 'useless': useless, 'deficits': sum(1 for r in balance if r['net'] < -0.01)}}
