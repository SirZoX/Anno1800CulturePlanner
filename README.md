<p align="center"><img src="icon.ico" width="96" alt="icon"></p>

# Anno 1800 Culture Planner

Reads your Anno 1800 savegame and the installed game data, then builds a local web page with two tabs:

- **Culture**: step-by-step orders to place your zoo, museum and botanical garden items.
- **Production**: goods balance (production vs consumption) and where to place the specialists of your trade unions, town halls and harbour offices.

## Features

- Reads savegames (`.a7s`) and game assets directly — no mods, no external packages.
- Detects completed and incomplete collections, duplicates and free slots per island.
- Generates ordered move / swap / build actions that respect the available slots.
- Labels buildings by compass position so you can find them on the map.
- Reads the game's own production/consumption statistics to find goods in deficit.
- Scores every specialist by the goods it adds to the buildings in its radius, weighted by deficit, and proposes place / swap / move orders.
- Live mode: watches your saves folder and reloads the page whenever you save.

## Requirements

- Windows with Anno 1800 installed (Ubisoft Connect path by default).
- Python 3.10+ (only to run from source).

## Usage

Live mode (recommended):

```
python serve.py
```

Opens http://127.0.0.1:8765/informe.html. Options: `--interval 10`, `--port 8765`, `--no-open`.

One-shot:

```
python annoCulture.py [path/to/save.a7s] [--open]
```

- By default the newest save under `Documents/Anno 1800/accounts/*/*/` is used.
- Override the game path with `--game` in `annoCulture.py`.
- The first run extracts the game catalog into `cache/catalog.json`; delete it after a game update.

## Standalone executable

```
python -m pip install pyinstaller
python -m PyInstaller --onefile --icon icon.ico --add-data "template.html;." --name Anno1800CulturePlanner serve.py
```

The executable is created at `dist/Anno1800CulturePlanner.exe`. The cache and the generated page are written next to it.

## Modules

| File | Role |
|---|---|
| `rda.py` | RDA v2.2 archive reader (savegames and game data) |
| `filedb.py` | FileDB v3 streaming reader |
| `gameData.py` | Catalog from `assets.xml` + Spanish texts + building footprints (cached) |
| `saveReader.py` | Items, specialists, buildings, positions and economy statistics per island |
| `planner.py` | Collections analysis, building labels (compass), placement advice |
| `orders.py` | Simulated, ordered move/swap/build orders respecting free slots |
| `production.py` | Goods balance, specialist effects in radius, placement orders |
| `annoCulture.py` | Builds `informe.html` from `template.html` |
| `serve.py` | Local server + save watcher (`version.json` drives page reload) |

## Assumptions

- Map orientation: +z is north, +x is east (`NORTH_SIGN` / `EAST_SIGN` in `planner.py`).
- Player islands are those with owner id 0.
- Collection bonus requires the full set in one building; partial sets only add item attractiveness.
- Items carried on ships are not read.
- Specialist radius is measured between building footprints (from `.ifo` files); buildings within 2 tiles of the edge are flagged.
- The same specialist does not stack twice on one building.
- Specialists with effects that are not measured in goods (workforce, maintenance, happiness...) are never proposed for replacement.
- Goods balance uses the latest statistics snapshot of the save, summed over all player islands.
- Item names are shown in Spanish.

## Disclaimer

Fan-made tool, not affiliated with or endorsed by Ubisoft. Anno is a trademark of Ubisoft Entertainment.
