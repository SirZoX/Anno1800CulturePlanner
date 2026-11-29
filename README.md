# Anno 1800 culture planner

Reads your Anno 1800 savegame and the installed game data, and builds a local web page with
ordered actions to place zoo, museum and botanical garden items (collections, duplicates, free slots).

Requirements: Python 3.10+ (no external packages) and Anno 1800 installed.

## Usage

Live mode (watches your saves and the page reloads itself):

```
python serve.py
```

Opens http://127.0.0.1:8765/informe.html. Options: `--interval 10`, `--port 8765`, `--no-open`.

One-shot:

```
python annoCulture.py [path/to/save.a7s] [--open]
```

By default it uses the newest save under `Documents/Anno 1800/accounts/*/*/`.
Game path defaults to the Ubisoft Connect location; override with `--game` in `annoCulture.py`.
The first run extracts the game catalog into `cache/catalog.json`; delete it after a game update.

## Modules

| File | Role |
|---|---|
| `rda.py` | RDA v2.2 archive reader (savegames and game data) |
| `filedb.py` | FileDB v3 streaming reader |
| `gameData.py` | Culture catalog from `assets.xml` + Spanish texts (cached) |
| `saveReader.py` | Items, buildings, empty slots and positions per island |
| `planner.py` | Collections analysis, building labels (compass), placement advice |
| `orders.py` | Simulated, ordered move/swap/build orders respecting free slots |
| `annoCulture.py` | Builds `informe.html` from `template.html` |
| `serve.py` | Local server + save watcher (`version.json` drives page reload) |

## Assumptions

- Map orientation: +z is north, +x is east (`NORTH_SIGN` / `EAST_SIGN` in `planner.py`).
- Player islands are those with owner id 0.
- Collection bonus requires the full set in one building; partial sets only add item attractiveness.
- Items carried on ships are not read.
