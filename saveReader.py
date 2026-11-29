"""Extracts culture items (placed and stored) per island from an Anno 1800 savegame."""
import collections
import struct
import zlib

import filedb
import rda


def int32(v):
    return struct.unpack_from('<i', v)[0]


def loadGameData(savePath):
    return zlib.decompress(rda.readFile(savePath, 'data.a7s'))


def readSessions(data):
    """Return [(sessionGuid, sessionDocBytes)] in save order."""
    sessions, path, current = [], [], None
    for kind, name, v in filedb.events(data):
        if kind == 'open':
            path.append(name)
            if path[-3:] == ['MetaGameManager', 'GameSessions', '#1']:
                current = {}
        elif kind == 'close':
            if path[-3:] == ['MetaGameManager', 'GameSessions', '#1'] and 'doc' in current:
                sessions.append((current.get('guid'), current['doc']))
            if path:
                path.pop()
        elif current is not None and path[-1] == 'SessionDesc' and name == 'SessionGUID':
            current['guid'] = int32(v)
        elif current is not None and name == 'BinaryData' and filedb.isFileDb(v):
            current['doc'] = v
    return sessions


def readAreaInfo(doc):
    """Return {areaId: {'cityNameGuid', 'cityName', 'owner'}} from GameSessionManager/AreaInfo."""
    infos, path, currentKey, current = {}, [], None, None
    for kind, name, v in filedb.events(doc):
        if kind == 'open':
            path.append(name)
            if path[-2:] == ['AreaInfo', '#1'] and len(path) == 3:
                current = infos.setdefault(currentKey, {})
        elif kind == 'close':
            if path:
                path.pop()
        elif len(path) == 2 and path[-1] == 'AreaInfo':
            currentKey = struct.unpack_from('<H', v)[0]
        elif current is not None and len(path) == 3 and path[-1] == '#1':
            if name == 'CityNameGuid':
                current['cityNameGuid'] = int32(v)
            elif name == 'CityName':
                current['cityName'] = v.decode('utf-16-le', 'replace').rstrip('\0')
        elif current is not None and len(path) == 4 and path[-1] == 'Owner' and name == 'id':
            current['owner'] = struct.unpack_from('<H', v)[0] if len(v) == 2 else int32(v)
    return infos


def readCultureItems(doc, itemGuids, buildingGuids, slotGuids=()):
    """Return {areaId: {'buildings', 'modules', 'stored', 'objects', 'bbox'}} with positions (x, z)."""
    areas, path, obj, objDepth = {}, [], None, 0

    def area(areaKey):
        return areas.setdefault(int(areaKey.split('_')[1]), {'buildings': [], 'modules': [], 'emptySlots': [], 'stored': [], 'objects': collections.Counter(), 'bbox': None})

    for kind, name, v in filedb.events(doc):
        if kind == 'open':
            path.append(name)
            if obj is None and len(path) > 4 and path[1] == 'AreaManagers' and path[-2:] == ['objects', '#1']:
                obj, objDepth = {'guid': None, 'id': None, 'pos': None, 'items': []}, len(path)
            continue
        if kind == 'close':
            if obj is not None and len(path) == objDepth:
                finishObject(area(path[2]), obj, buildingGuids, slotGuids)
                obj = None
            if path:
                path.pop()
            continue
        if len(path) < 3 or path[1] != 'AreaManagers':
            continue
        if obj is not None and len(path) == objDepth:
            if name == 'guid':
                obj['guid'] = int32(v)
            elif name == 'ID':
                obj['id'] = struct.unpack_from('<q', v)[0] if len(v) == 8 else int32(v)
            elif name == 'Position' and len(v) >= 12:
                x, _, z = struct.unpack_from('<fff', v)
                obj['pos'] = (round(x, 1), round(z, 1))
        elif name == 'GUID' and len(v) >= 4 and int32(v) in itemGuids:
            if obj is not None and path[-2:] == ['SocketItems', '#1']:
                obj['items'].append(int32(v))
            elif 'AreaSlotContainer' in path:
                area(path[2])['stored'].append(int32(v))
    return areas


def finishObject(area, obj, buildingGuids, slotGuids):
    area['objects'][obj['guid']] += 1
    if obj['pos']:
        x, z = obj['pos']
        b = area['bbox'] or [x, z, x, z]
        area['bbox'] = [min(b[0], x), min(b[1], z), max(b[2], x), max(b[3], z)]
    if obj['guid'] in buildingGuids:
        area['buildings'].append({'id': obj['id'], 'guid': obj['guid'], 'pos': obj['pos']})
    if obj['guid'] in slotGuids and not obj['items']:
        area['emptySlots'].append({'guid': obj['guid'], 'pos': obj['pos']})
    if obj['items']:
        area['modules'].append({'guid': obj['guid'], 'pos': obj['pos'], 'items': obj['items']})


def readSave(savePath, itemGuids, buildingGuids, slotGuids=()):
    """Return [{'session': guid, 'areas': {...}, 'areaInfo': {...}}]."""
    result = []
    for sessionGuid, doc in readSessions(loadGameData(savePath)):
        areas = readCultureItems(doc, itemGuids, buildingGuids, slotGuids)
        result.append({'session': sessionGuid, 'areas': areas, 'areaInfo': readAreaInfo(doc)})
    return result
