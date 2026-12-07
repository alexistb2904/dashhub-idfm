# Île-de-France Mobilités for DashHub

See your next Métro, RER, train, tram or bus on a Nest Hub, phone or any DashHub display. Set up to three favourites and add departure boards and service alerts to your dashboard.

## Preview

**DashHub running against simulated PRIM data.** These screenshots do not show live departures.

![DashHub dashboard showing Metro departures from Châtelet and a simulated service disruption](docs/screenshots/dashboard-test.jpg)

![Compact departure widget showing estimated countdowns and a separately labelled scheduled departure](docs/screenshots/departures-compact-test.jpg)

## Install

1. Use **DashHub 0.3.3 or later**. Download this repository via **Code → Download ZIP**, then import it from **Editor → Extensions → Install from ZIP**. For a manual install, copy the files into an `idfm` folder under DashHub's `extensions` directory and restart DashHub.
2. Create an account on [PRIM](https://prim.iledefrance-mobilites.fr/) and generate an API key. Enable the **Île-de-France Mobilités** extension and enter the key in its settings. Keep the key out of GitHub.
3. Start with **Châtelet**, the prefilled example. For a different stop or platform, find its `MonitoringRef` in the [PRIM real-time coverage dataset](https://prim.iledefrance-mobilites.fr/fr/jeux-de-donnees/perimetre-des-donnees-tr-disponibles-plateforme-idfm).
4. Optionally enter a route reference (`STIF:Line::C…:`) to filter departures and enable service updates. To show one direction, enter part of its terminal name.
5. Add **Next departures** or **Service updates** to a page and select a favourite. Disruption notifications are off by default. Existing messages don't trigger a notification when the extension starts.

## Data and privacy

- Departures come from [StopMonitoring](https://prim.iledefrance-mobilites.fr/fr/apis/idfm-ivtr-requete_unitaire) and service updates from [GeneralMessage](https://prim.iledefrance-mobilites.fr/fr/apis/idfm-ivtr-info_trafic). Data: Île-de-France Mobilités / PRIM, under the [Mobility License](https://prim.iledefrance-mobilites.fr/fr/licence).
- The key stays in DashHub's settings on your computer and is sent only to PRIM over HTTPS. The extension doesn't request your location or need a separate backend.
- DashHub shares a cache across displays and queries PRIM at most every five minutes per stop or route while a display is connected. Three different favourites use about 864 requests per day per API at that rate, before restarts or settings changes. PRIM's default quota is 1,000 per day per API.
- Cancelled departures are hidden. Scheduled times are labelled when no estimate is available. If a request fails, the last known data is briefly displayed and then expires. Not every stop is covered.
- For automations, the first favourite exposes `idfm.slots.1.disrupted` and `idfm.slots.1.minutes`. The latter is `null` without a fresh departure. Alerts require a running DashHub instance with a display connected.

## Test and build

```sh
python -m pip install aiohttp
python -m unittest discover -s tests -v
node --check widget.js
python scripts/build_zip.py
```

The tests use simulated PRIM responses. Live data requires your own API key. Regenerate the screenshots with a built DashHub checkout, its server dependencies, and Playwright's Chromium:

```sh
python scripts/capture_screenshots.py /path/to/DashHub . docs/screenshots
```
