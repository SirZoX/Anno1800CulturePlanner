"""Builds (and caches) the culture and production catalog from the installed game's assets.xml and texts."""
import glob
import json
import os
import re
import xml.etree.ElementTree as ET

import rda

ASSETS_PATH = 'data/config/export/main/asset/assets.xml'
CULTURE_TEMPLATES = ('CultureItem', 'ItemSet', 'CultureBuilding', 'CultureBuildingColony', 'CultureModule')
SESSION_PREFIX = 'Session'
CATALOG_VERSION = 2
# Defaults taken from templates.xml (assets only store overrides).
DEFAULT_ALLOCATION = {'GuildhouseItem': 'GuildHouse', 'TownhallItem': 'TownHall', 'HarborOfficeItem': 'HarborOffice'}
HOLDER_TEMPLATES = {'Guildhouse': 'GuildHouse', 'HarborOffice': 'HarborOffice'}
DEFAULT_RADIUS, DEFAULT_SOCKETS, DEFAULT_CYCLE = 20, 3, 30


def latestEntry(mainData, entryName):
    """Return the path of the newest data*.rda containing entryName."""
    found = None
    for path in sortedRdas(mainData):
        try:
            if any(e[0] == entryName for e in rda.readEntries(path)):
                found = path
        except Exception:
            pass
    return found


def loadTexts(mainData, language):
    name = 'data/config/gui/texts_%s.xml' % language
    raw = rda.readFile(latestEntry(mainData, name), name)
    texts = {}
    for t in ET.fromstring(raw).iter('Text'):
        guid, text = t.find('GUID'), t.find('Text')
        if guid is not None and text is not None and text.text:
            texts[int(guid.text)] = text.text
    return texts


def leafValues(node, prefix=''):
    """Flatten non-empty leaf values of an XML subtree into {'A/B': value}."""
    out = {}
    for child in node:
        key = prefix + child.tag
        if len(child):
            out.update(leafValues(child, key + '/'))
        elif child.text and child.text.strip():
            out[key] = child.text.strip()
    return out


def numberList(values, path, fields, types):
    return [[t(item.findtext(f) or 0) for f, t in zip(fields, types)] for item in values.iterfind(path)]


def parseSpecialist(values, template, name):
    effects = {}
    for section in values:
        if section.tag.endswith('Upgrade') and len(section):
            effects.update(leafValues(section, section.tag + '/'))
    return {
        'name': name, 'allocation': values.findtext('Item/Allocation') or DEFAULT_ALLOCATION[template], 'rarity': values.findtext('Item/Rarity') or '',
        'targets': [int(g.text) for g in values.iterfind('ItemEffect/EffectTargets/Item/GUID') if g.text],
        'productivity': float(values.findtext('FactoryUpgrade/ProductivityUpgrade/Value') or 0),
        'additionalOutput': numberList(values, 'FactoryUpgrade/AdditionalOutput/Item', ('Product', 'AdditionalOutputCycle', 'Amount'), (int, int, float)),
        'replaceInputs': numberList(values, 'FactoryUpgrade/ReplaceInputs/Item', ('OldInput', 'NewInput'), (int, int)),
        'inputAmount': numberList(values, 'FactoryUpgrade/InputAmountUpgrade/Item', ('Product', 'Amount'), (int, float)),
        'goodConsumption': numberList(values, 'ResidenceUpgrade/GoodConsumptionUpgrade/Item', ('ProvidedNeed', 'AmountInPercent'), (int, float)),
        'effects': effects,
    }


def parseAssets(raw):
    items, sets, buildings, modules, buffs, sessions, pools, residences = {}, {}, {}, {}, {}, {}, {}, {}
    factories, specialists, holders, populations, models = {}, {}, {}, {}, {}
    for _, asset in ET.iterparse(__import__('io').BytesIO(raw)):
        if asset.tag != 'Asset':
            continue
        template = asset.findtext('Template') or ''
        guidText = asset.findtext('Values/Standard/GUID')
        if not guidText:
            asset.clear()
            continue
        guid = int(guidText)
        values = asset.find('Values')
        name = values.findtext('Standard/Name')
        model = values.findtext('Object/Variations/Item/Filename')
        if model:
            models[guid] = model
        if values.find('FactoryBase/FactoryOutputs') is not None:
            factories[guid] = {'name': name, 'cycle': float(values.findtext('FactoryBase/CycleTime') or DEFAULT_CYCLE),
                               'outputs': numberList(values, 'FactoryBase/FactoryOutputs/Item', ('Product', 'Amount'), (int, float)),
                               'inputs': numberList(values, 'FactoryBase/FactoryInputs/Item', ('Product', 'Amount'), (int, float))}
        if template in DEFAULT_ALLOCATION:
            specialists[guid] = parseSpecialist(values, template, name)
        elif template in HOLDER_TEMPLATES:
            allocation = values.findtext('ItemContainer/SocketAllocation') or HOLDER_TEMPLATES[template]
            holders[guid] = {'name': name, 'allocation': allocation.split(';')[-1], 'radius': float(values.findtext('ItemContainer/SocketScopeRadius') or DEFAULT_RADIUS),
                             'sockets': int(values.findtext('ItemContainer/SocketCount') or DEFAULT_SOCKETS)}
        elif template == 'PopulationLevel7':
            populations[guid] = {int(i.findtext('Product')): float(i.findtext('Amount') or 0) for i in values.iterfind('PopulationLevel7/PopulationInputs/Item') if i.findtext('Product')}
        elif template == 'CultureItem':
            attr = values.findtext('CultureUpgrade/AttractivenessUpgrade/Value')
            boost = values.find('CultureUpgrade/ItemSetUpgrade/Item')
            items[guid] = {'name': name, 'set': int(values.findtext('Item/ItemSet') or 0), 'module': int(values.findtext('CultureUpgrade/ChangeModule') or 0), 'attractiveness': int(attr or 0),
                           'boostSet': int(boost.findtext('ItemSet') or 0) if boost is not None else 0, 'boostPercent': int(boost.findtext('AttractivenessUpgradePercent') or 0) if boost is not None else 0}
        elif template == 'ItemSet':
            regionBuffs = {r.tag: int(r.findtext('SetBuff') or 0) for r in values.iterfind('ItemSocketSet/RegionSetBuff/*')}
            defaultBuff = int(values.findtext('ItemSocketSet/SetBuff') or 0) or next(iter(regionBuffs.values()), 0)
            sets[guid] = {'name': name, 'buff': defaultBuff, 'regionBuffs': regionBuffs, 'scope': values.findtext('ItemSocketSet/BuffScope')}
        elif template in ('CultureBuilding', 'CultureBuildingColony'):
            buildings[guid] = {'name': name, 'region': values.findtext('Building/AssociatedRegions'), 'sets': [int(s.text) for s in values.iter('Set') if s.text], 'modules': [int(m.text) for m in values.iter('ModuleGUID') if m.text]}
        elif template == 'CultureModule':
            modules[guid] = {'name': name, 'slot': int(values.findtext('Building/PickingAsset') or 0)}
        elif template.startswith('ResidenceBuilding'):
            residences[guid] = {'name': name, 'level': int(values.findtext('Residence7/PopulationLevel7') or 0)}
        elif template == 'ItemEffectTargetPool':
            pools[guid] = [int(g.text) for g in values.iterfind('ItemEffectTargetPool/EffectTargetGUIDs/Item/GUID') if g.text]
        elif template.startswith(SESSION_PREFIX):
            sessions[guid] = {'name': name}
        elif values.find('ItemEffect') is not None:
            effects = {}
            for section in values:
                if section.tag.endswith('Upgrade') or section.tag == 'Buff':
                    effects.update(leafValues(section, section.tag + '/'))
            targets = [int(g.text) for g in values.iterfind('ItemEffect/EffectTargets/Item/GUID') if g.text]
            buffs[guid] = {'name': name, 'effects': effects, 'targets': targets}
        asset.clear()
    usedBuffs = {s['buff'] for s in sets.values()} | {b for s in sets.values() for b in s['regionBuffs'].values()}
    buffs = {g: b for g, b in buffs.items() if g in usedBuffs}
    catalog = {'items': items, 'sets': sets, 'buildings': buildings, 'modules': modules, 'buffs': buffs, 'sessions': sessions, 'pools': pools, 'residences': residences,
               'factories': factories, 'specialists': specialists, 'holders': holders, 'populations': populations}
    return catalog, models


def expandPools(guids, pools, seen=None):
    seen = set() if seen is None else seen
    out = set()
    for g in guids:
        if g not in seen:
            seen.add(g)
            out |= expandPools(pools[g], pools, seen) if g in pools else {g}
    return out


def sortedRdas(mainData):
    return sorted(glob.glob(os.path.join(mainData, 'data*.rda')), key=lambda p: int(re.findall(r'\d+', os.path.basename(p))[0]))


def loadFootprints(mainData, models, guids):
    """Return {guid: [width, depth]} in tiles from the BuildBlocker of each building's .ifo file."""
    ifoOf = {g: models[g][:-4] + '.ifo' for g in guids if models.get(g, '').endswith('.cfg')}
    wanted, location = set(ifoOf.values()), {}
    for path in sortedRdas(mainData):
        try:
            for entry in rda.readEntries(path):
                if entry[0] in wanted:
                    location[entry[0]] = path
        except Exception:
            pass
    raws = {}
    for path in set(location.values()):
        raws.update(rda.readFiles(path, {n for n, p in location.items() if p == path}))
    sizes = {}
    for guid, name in ifoOf.items():
        block = re.search(rb'<BuildBlocker>(.*?)</BuildBlocker>', raws.get(name, b''), re.S)
        if block:
            xs = [float(v) for v in re.findall(rb'<xf>([-\d.]+)</xf>', block.group(1))]
            zs = [float(v) for v in re.findall(rb'<zf>([-\d.]+)</zf>', block.group(1))]
            if xs and zs:
                sizes[guid] = [max(xs) - min(xs), max(zs) - min(zs)]
    return sizes


def loadCatalog(gameDir, cacheFile, language='spanish'):
    if os.path.exists(cacheFile):
        with open(cacheFile, encoding='utf-8') as f:
            catalog = json.load(f)
        if catalog.get('version') == CATALOG_VERSION:
            return catalog
    mainData = os.path.join(gameDir, 'maindata')
    raw = rda.readFile(latestEntry(mainData, ASSETS_PATH), ASSETS_PATH)
    catalog, models = parseAssets(raw)
    del raw
    targets = expandPools({t for s in catalog['specialists'].values() for t in s['targets']}, catalog['pools'])
    catalog['footprints'] = loadFootprints(mainData, models, targets | set(catalog['holders']) | set(catalog['factories']) | set(catalog['residences']))
    catalog['version'] = CATALOG_VERSION
    texts = loadTexts(mainData, language)
    catalog['texts'] = texts
    with open(cacheFile, 'w', encoding='utf-8') as f:
        json.dump(catalog, f, ensure_ascii=False)
    with open(cacheFile, encoding='utf-8') as f:
        return json.load(f)
