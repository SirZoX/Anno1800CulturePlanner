"""Anno 1800 culture planner: reads a savegame and builds an interactive HTML page with placement orders.

One-shot:   python annoCulture.py [savegame.a7s] [--open]
Live mode:  python serve.py   (watches your saves and keeps the page up to date)
"""
import argparse
import datetime
import glob
import json
import os
import sys
import webbrowser

import gameData
import planner
import production
import saveReader

DEFAULT_GAME = 'C:/Program Files (x86)/Ubisoft/Ubisoft Game Launcher/games/Anno 1800'
frozen = getattr(sys, 'frozen', False)
HERE = os.path.dirname(sys.executable) if frozen else os.path.dirname(os.path.abspath(__file__))
RESOURCES = getattr(sys, '_MEIPASS', HERE)
DEFAULT_OUT = os.path.join(HERE, 'informe.html')


def newestSave():
    pattern = os.path.join(os.path.expanduser('~'), 'Documents', 'Anno 1800', 'accounts', '*', '*', '*.a7s')
    saves = [p for p in glob.glob(pattern) if os.path.basename(p) != 'accountdata.a7s']
    return max(saves, key=os.path.getmtime) if saves else None


def loadCatalog(gameDir=DEFAULT_GAME):
    os.makedirs(os.path.join(HERE, 'cache'), exist_ok=True)
    return gameData.loadCatalog(gameDir, os.path.join(HERE, 'cache', 'catalog.json'))


def generate(catalog, savePath, out=DEFAULT_OUT):
    """Build the page for a savegame. Returns the version string written to version.json."""
    slotGuids = {m['slot'] for m in catalog['modules'].values() if m.get('slot')}
    save = saveReader.readSave(savePath, {int(g) for g in catalog['items']}, {int(g) for g in catalog['buildings']}, slotGuids, {int(g) for g in catalog['specialists']}, production.trackedGuids(catalog))
    model = planner.Planner(catalog, save).model(os.path.basename(savePath))
    model['production'] = production.ProductionPlanner(catalog, save).model()
    savedAt = datetime.datetime.fromtimestamp(os.path.getmtime(savePath))
    model['version'] = '%s@%d' % (os.path.basename(savePath), os.path.getmtime(savePath))
    model['savedAt'] = savedAt.strftime('%d/%m %H:%M')
    with open(os.path.join(RESOURCES, 'template.html'), encoding='utf-8') as f:
        page = f.read().replace('/*DATA*/null', json.dumps(model, ensure_ascii=False).replace('</', '<\\/'))
    tmp = out + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(page)
    os.replace(tmp, out)
    with open(os.path.join(os.path.dirname(out), 'version.json'), 'w', encoding='utf-8') as f:
        json.dump({'version': model['version']}, f)
    return model['version']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('save', nargs='?', default=None)
    parser.add_argument('--game', default=DEFAULT_GAME)
    parser.add_argument('--out', default=DEFAULT_OUT)
    parser.add_argument('--open', action='store_true', help='open the page in the default browser')
    args = parser.parse_args()
    savePath = args.save or newestSave()
    if not savePath:
        sys.exit('No savegame found')
    generate(loadCatalog(args.game), savePath, args.out)
    print('Page written to', os.path.abspath(args.out))
    if args.open:
        webbrowser.open('file:///' + os.path.abspath(args.out).replace('\\', '/'))


if __name__ == '__main__':
    main()
