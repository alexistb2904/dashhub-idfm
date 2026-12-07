# Île-de-France Mobilités for DashHub

See your next Métro, RER, train, tram or bus on a Nest Hub, phone or any DashHub display. Set up to three favourites and choose the level of detail each display needs.

## Preview

**DashHub running against simulated PRIM data.** These screenshots do not show live departures.

![Six transit widgets on a dark DashHub dashboard](docs/screenshots/dashboard-dark-test.jpg)

![The same dashboard in light mode](docs/screenshots/dashboard-light-test.jpg)

![Compact tiles showing a disruption, no reported disruptions, and a service notice](docs/screenshots/status-compact-test.jpg)

## Widgets

| Widget | Use it to |
| --- | --- |
| **Next departure** | See when the next service leaves one favourite stop. |
| **Next departures** | Compare upcoming services at one stop, with scheduled times labelled separately. |
| **My stops** | Compare the next departure at each configured favourite. |
| **Line status** | See disruption, service notice, no reported disruption, or unavailable. Each state has its own icon and colour. |
| **Service updates** | Read the messages associated with a favourite's route. |
| **Line departures** | Browse upcoming departures at all covered stops returned by PRIM for one line. The list is alphabetical, not a route map or vehicle tracker. |

## Install

1. Use **DashHub 0.3.3 or later**. Download this repository via **Code → Download ZIP**, then import it from **Editor → Extensions → Install from ZIP**. For a manual install, copy the files into an `idfm` folder under DashHub's `extensions` directory and restart DashHub.
2. Create an account on [PRIM](https://prim.iledefrance-mobilites.fr/) and generate an API key. Enable the **Île-de-France Mobilités** extension and enter the key in its settings. Keep the key out of GitHub.
3. Start with **Châtelet**, the prefilled example. For a different stop or platform, find its `MonitoringRef` in the [PRIM real-time coverage dataset](https://prim.iledefrance-mobilites.fr/fr/jeux-de-donnees/perimetre-des-donnees-tr-disponibles-plateforme-idfm).
4. Optionally enter a route reference (`STIF:Line::C…:`) to filter departures and enable service updates. To show one direction, enter part of its terminal name.
5. Add a widget to a page and select a favourite. To populate **Line departures**, turn on **Line board for favourite** and provide a route reference; a stop reference is not required for line-only widgets. Disruption notifications are off by default. Existing messages don't trigger a notification when the extension starts.

## Line badges

Line badges distinguish Métro, RER, Transilien and other trains, tram, bus, cable car, and funicular. The badge shows the route's number or letter in its official colour; the vehicle pictogram is drawn by this extension, not an operator logo. Service status keeps its own icon and colour. Unknown routes retain a neutral label when the timetable provides one.

The bundled [line catalogue](line-catalog.json) is a local snapshot of the Île-de-France Mobilités [public line reference dataset](https://prim.iledefrance-mobilites.fr/fr/jeux-de-donnees/referentiel-des-lignes) (retrieved 2026-12-07, [ODbL 1.0, French version](https://opendatacommons.org/licenses/odbl/1-0/)). The extracted data is also available under ODbL 1.0, separately from the extension code. DashHub does not fetch pictures or call another API to render these badges.

To refresh the snapshot, download the dataset JSON and run:

```sh
python scripts/build_line_catalog.py referentiel-des-lignes.json line-catalog.json
```

## Data and privacy

- Per-stop departures come from [StopMonitoring](https://prim.iledefrance-mobilites.fr/fr/apis/idfm-ivtr-requete_unitaire), whole-line departures from [Line query](https://prim.iledefrance-mobilites.fr/fr/apis/idfm-ivtr-requete_ligne), and service updates from [GeneralMessage](https://prim.iledefrance-mobilites.fr/fr/apis/idfm-ivtr-info_trafic). Data: Île-de-France Mobilités / PRIM, under the [Mobility License](https://prim.iledefrance-mobilites.fr/fr/licences).
- The key stays in DashHub's settings on your computer and is sent only to PRIM over HTTPS. The extension doesn't request your location or need a separate backend.
- DashHub shares a cache across displays and queries PRIM at most every five minutes per stop or route while a display is connected. Three different favourites use about 864 requests per day per API at that rate, before restarts or settings changes. Check your PRIM allowances separately for each API; the line feed is optional and has its own allowance.
- Cancelled departures are hidden. Scheduled times are labelled when no estimate is available. If a request fails, the last known data is briefly displayed and then expires. Not every stop is covered.
- For automations, the first favourite exposes `idfm.slots.1.disrupted` and `idfm.slots.1.minutes`. The latter is `null` without a fresh departure. Alerts require a running DashHub instance with a display connected.

## Test and build

```sh
python -m pip install aiohttp
python -m unittest discover -s tests -v
node --check widget.js
python scripts/build_zip.py
```

The tests use simulated PRIM responses. The browser check exercises all six widgets, the actual DashHub theme switch, and distinct line-status icons and colours at compact size. Live data requires your own API key. Regenerate the screenshots with a built DashHub checkout, its server dependencies, and Playwright's Chromium:

```sh
python scripts/capture_screenshots.py /path/to/DashHub . docs/screenshots
```
