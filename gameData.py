"""Builds (and caches) the culture catalog from the installed game's assets.xml and texts."""
import glob
import json
import os
import re
import xml.etree.ElementTree as ET

import rda

ASSETS_PATH = 'data/config/export/main/asset/assets.xml'
CULTURE_TEMPLATES = ('CultureItem', 'ItemSet', 'CultureBuilding', 'CultureBuildingColony', 'CultureModule')
SESSION_PREFIX = 'Session'


def latestEntry(mainData, entryName):
    """Return the path of the newest data*.rda containing entryName."""
    found = None
    rdas = sorted(glob.glob(os.path.join(mainData, 'data*.rda')), key=lambda p: int(re.findall(r'\d+', os.path.basename(p))[0]))
    for path in rdas:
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


def parseAssets(raw):
    items, sets, buildings, modules, buffs, sessions, pools, residences = {}, {}, {}, {}, {}, {}, {}, {}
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
        if template == 'CultureItem':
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
            residences[guid] = name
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
    return {'items': items, 'sets': sets, 'buildings': buildings, 'modules': modules, 'buffs': buffs, 'sessions': sessions, 'pools': pools, 'residences': residences}


def loadCatalog(gameDir, cacheFile, language='spanish'):
    if os.path.exists(cacheFile):
        with open(cacheFile, encoding='utf-8') as f:
            return json.load(f)
    mainData = os.path.join(gameDir, 'maindata')
    raw = rda.readFile(latestEntry(mainData, ASSETS_PATH), ASSETS_PATH)
    catalog = parseAssets(raw)
    del raw
    texts = loadTexts(mainData, language)
    catalog['texts'] = texts
    with open(cacheFile, 'w', encoding='utf-8') as f:
        json.dump(catalog, f, ensure_ascii=False)
    with open(cacheFile, encoding='utf-8') as f:
        return json.load(f)
