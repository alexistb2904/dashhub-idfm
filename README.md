# Île-de-France Mobilités for DashHub

See your next Métro, RER, train, tram or bus on a Nest Hub, phone or any DashHub display. Pick stops and lines directly in each widget. No PRIM identifiers to look up.

## Preview

**DashHub running against simulated PRIM data.** These screenshots do not show live departures.

![Six transit widgets on a dark DashHub dashboard](docs/screenshots/dashboard-dark-test.jpg)

![The same dashboard in light mode](docs/screenshots/dashboard-light-test.jpg)

![A portrait phone layout showing urgent, soon, and later departures](docs/screenshots/dashboard-portrait-test.jpg)

![Compact tiles showing a disruption, no reported disruptions, and a service notice](docs/screenshots/status-compact-test.jpg)

![The editor with two selected line chips and the PRIM quota note](docs/screenshots/widget-settings-test.jpg)

## Widgets

| Widget | Use it to |
| --- | --- |
| **Next departure** | See when the next service leaves one selected stop. |
| **Next departures** | Compare upcoming services at one stop, with scheduled times labelled separately. |
| **My stops** | Compare the next departure at the selected stops. |
| **Line status** | See disruption, service notice, no reported disruption, or unavailable. Each state has its own icon and colour. |
| **Service updates** | Read the messages for the selected lines. |
| **Line departures** | Browse upcoming departures at all covered stops returned by PRIM for the selected lines. The list is alphabetical, not a route map or vehicle tracker. |

## Install

1. Use **DashHub 0.3.3 or later**. Download this repository via **Code → Download ZIP**, then import it from **Editor → Extensions → Install from ZIP**. For a manual install, copy the files into an `idfm` folder under DashHub's `extensions` directory and restart DashHub.
2. Create an account on [PRIM](https://prim.iledefrance-mobilites.fr/) and generate an API key. Enable the **Île-de-France Mobilités** extension and enter the key in its settings. Keep the key out of GitHub.
3. Add a transit widget in the editor, click it, and open **Content** in its settings. For status, alerts, or the whole-line board, choose **Lines → Add**, type a name or number (for example **14**, **RER A**, or **T3a**), and pick a result. Repeat to add more lines; click an existing chip to remove it.
4. For departures, type a station or town into **Search for a stop**, then pick a result in **Stop** or **Stops**. You can show all lines at the stop or pick specific ones. **Advanced options** lets you filter by terminal. Search is local and does not use PRIM quota.

New widgets start empty and do not request transit data until you choose a stop or line. The extension settings only hold the PRIM key, optional disruption notifications, and the optional background refresh switch. Existing widgets and automation paths from version 1.0 remain readable; making a selection in an old widget switches it to the new settings.

## Line badges

Line badges distinguish Métro, RER, Transilien and other trains, tram, bus, cable car, and funicular. The badge shows the route's number or letter in its official colour; the vehicle pictogram is drawn by this extension, not an operator logo. Service status keeps its own icon and colour. Unknown routes retain a neutral label when the timetable provides one.

The bundled [line catalogue](line-catalog.json) is a local snapshot of the Île-de-France Mobilités [public line reference dataset](https://prim.iledefrance-mobilites.fr/fr/jeux-de-donnees/referentiel-des-lignes) (retrieved 2026-12-07, [ODbL 1.0, French version](https://opendatacommons.org/licenses/odbl/1-0/)). The extracted data is also available under ODbL 1.0, separately from the extension code. DashHub does not fetch pictures or call another API to render these badges.

The bundled stop picker is based on [Stops and associated lines](https://data.iledefrance-mobilites.fr/explore/dataset/arrets-lignes/), also from Île-de-France Mobilités (ODbL 1.0; snapshot retrieved 2026-12-07). Catalogue coverage and live PRIM coverage differ: some selectable stops or lines do not return real-time data. The widget reports that rather than inventing a prediction.

To regenerate the catalogues from their JSON exports:

```sh
python scripts/build_line_catalog.py referentiel-des-lignes.json line-catalog.json
python scripts/build_stop_catalog.py arrets-lignes.json stop-catalog
```

## Data and privacy

- Per-stop departures come from [StopMonitoring](https://prim.iledefrance-mobilites.fr/fr/apis/idfm-ivtr-requete_unitaire), whole-line departures from [Line query](https://prim.iledefrance-mobilites.fr/fr/apis/idfm-ivtr-requete_ligne), and service updates from [GeneralMessage](https://prim.iledefrance-mobilites.fr/fr/apis/idfm-ivtr-info_trafic). Data: Île-de-France Mobilités / PRIM, under the [Mobility License](https://prim.iledefrance-mobilites.fr/fr/licences).
- The key stays in DashHub's settings on your computer and is sent only to PRIM over HTTPS. The extension doesn't request your location or need a separate backend.
- Widgets and displays share one cache per stop or line and PRIM endpoint. A stop with several line filters still needs only one stop request. There is no widget selection cap. Requests are spaced out, refresh intervals grow with the number of unique sources, and PRIM rate-limit responses trigger a pause. The [standard PRIM plan](https://prim.iledefrance-mobilites.fr/fr/notre-offre) lists 1,000 daily requests for each of the relevant real-time products. Other apps using your key and restarts can affect that quota.
- Cancelled departures are hidden. Scheduled times are labelled when no estimate is available. If a request fails, the last known data is briefly displayed and then expires. Not every stop is covered.
## Automations

In a DashHub automation, use **When conditions become true** (trigger) or add a condition to another trigger. Widget state is available under `idfm.widgets.<widget-id>.items.0.` for the first selected stop or line (`items.1` for the second, etc.). Existing favourite automations using `idfm.slots.1.` through `idfm.slots.3.` still resolve.

| State | Values |
| --- | --- |
| `departure_state` | `due` (30 seconds or less), `soon` (31 seconds to 3 minutes), `later`, `empty` (valid feed with no upcoming departure), `unavailable`. |
| `due`, `soon` | Boolean state shortcuts. They are false when the feed is unavailable. |
| `minutes`, `seconds_remaining` | Time to next departure, or `null` without a usable result. |
| `estimated` | `true` for an estimate, `false` for a scheduled time, `null` without a departure. |
| `next_destination`, `next_departure_at` | Destination and Unix timestamp in seconds, or `null` when absent. |
| `departures_available`, `traffic_available` | Whether each feed is currently usable. |
| `service_status`, `disrupted` | `clear`, `notices`, `disrupted`, or `unknown`; the boolean shortcut is true only for known disruptions. |

Example: when `idfm.widgets.<widget-id>.items.0.seconds_remaining <= 180` and `idfm.widgets.<widget-id>.items.0.estimated` is true, run your chosen action. For a disruption, use `idfm.widgets.<widget-id>.items.0.disrupted` is true. Use **When conditions become true**, not **State changes** on the countdown, to avoid running at each tick.

Automations use the server's poll interval, not the widget's display clock; transit estimates are not exact. Enable **Keep automation data updated without a display** to keep monitoring while DashHub runs with no dashboard open. Otherwise, state becomes unavailable on the next poll and the extension makes no background requests.

## Test and build

```sh
python -m pip install aiohttp
python -m unittest discover -s tests -v
node --check widget.js
python scripts/build_zip.py
```

The tests use simulated PRIM responses. The browser check exercises all six widgets in light and dark mode across 13 viewport sizes (320 × 568 to 3840 × 2160), including a portrait layout. Countdown colour marks due (red) and soon (amber); later departures stay neutral. Cached times are muted. Short status and countdown tiles prioritise the live status over the update timestamp. Live data requires your own API key. Regenerate the screenshots with a built DashHub checkout, its server dependencies, and Playwright's Chromium:

```sh
python scripts/check_automations.py /path/to/DashHub .
python scripts/capture_screenshots.py /path/to/DashHub . docs/screenshots
```
