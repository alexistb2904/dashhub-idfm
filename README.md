# Île-de-France Mobilités for DashHub

Check your next train, bus or tram from a DashHub screen. The extension covers lines listed in the Île-de-France Mobilités catalogue: Métro, RER, Transilien and other trains, tram, bus, cable car and funicular. The catalogue tells you where you can look. PRIM determines where live data is available.

## Dashboard preview

These captures show the actual DashHub interface with simulated PRIM responses. They don't say which example lines have coverage today.

![Métro, RER, Transilien, tram, bus, cable car and funicular on the same dashboard](docs/screenshots/transport-modes-test.jpg)

![The departure and comparison widgets on a dark dashboard](docs/screenshots/dashboard-dark-test.jpg)

![The same widgets in light mode](docs/screenshots/dashboard-light-test.jpg)

![Transit widgets on a phone-sized screen](docs/screenshots/dashboard-portrait-test.jpg)

## Install

1. Use **DashHub 0.3.3 or later**. Download the extension ZIP and import it from **Editor → Extensions → Install from ZIP**.
2. Get an API key from [PRIM](https://prim.iledefrance-mobilites.fr/). Enable **Île-de-France Mobilités** and paste the key in the extension settings. You only need to do this once. The key stays on your computer and is sent only to PRIM over HTTPS.
3. Add a widget to a page. Click it and open **Content** in the editor.

## Pick a stop or a line

New widgets start empty. In a departure widget, open **Line**, type a name or number, then pick **Towards** and **Stop**. Selecting a direction narrows the stop list to the platforms that serve it. For example, pick **M1 → La Défense → Châtelet**. If you want all departures from a stop, leave **Line** empty and choose a **Town** under **Advanced options**.

In **Line status**, **Service updates** and **Line departures**, use **Lines → Add** to pick as many lines as you want. Click a chip to remove it. Searching the catalogues doesn't use your PRIM key or quota.

## Pick a widget

| Widget | What it shows |
| --- | --- |
| Next departure | The next train, bus or tram at one stop. |
| Next departures | Several upcoming departures at one stop. If PRIM only has a scheduled time, the widget says so. |
| My stops | The next departure at each selected stop. |
| Line status | A quick read on disruptions, service notices and coverage for your lines. |
| Service updates | The messages PRIM publishes for your lines. |
| Line departures | Next departures at the stops returned by PRIM for one or more lines. Stops are listed alphabetically. |

## What traffic status means

- **Disruption reported:** PRIM returned an active disruption message for the line.
- **No disruptions reported:** the request succeeded and PRIM returned no active disruption. That does not rule out an incident the feed hasn't reported.
- **Route not covered:** PRIM rejected the route as unknown or unsupported for this service.
- **No traffic data:** PRIM did not provide enough information to tell. This stays gray.

Service notices use a separate icon and colour. Auth errors, rate limits and connection failures never turn the status green. Cached departures are marked and eventually dropped rather than shown as current.

## PRIM quotas in December 2026

The [standard PRIM plan](https://prim.iledefrance-mobilites.fr/fr/notre-offre) allows **1,000 requests per day for each** of the products used here: next departures at one stop, departures for one line, and screen traffic messages. Stop and screen-message requests also have a documented default limit of **5 per second**. Check **Ma consommation API** in PRIM if you share the key with other apps.

The extension counts **unique sources**, not widgets. At five minutes, one source costs about **288 calls in 24 hours**, or **96 in eight hours**. Several widgets at the same stop already share one fetch. Four distinct stops on one line share the line feed when it covers those stops. A line board can also supply nearby widgets that already track that line.

DashHub estimates continuous use at the normal cadence. If the estimate for an arrivals API exceeds **960 calls in 24 hours**, it uses the global arrivals feed where it can verify coverage. A global fetch every two minutes is about **720 calls per day**. The app keeps the departures it needs as the response arrives. If the feed is missing a stop or a line, it can use the narrower API for that source. It doesn't fan out to the other endpoints on a global rate-limit error. This happens in the background without new settings or notifications.

The 24-hour figures are estimates, not the remaining quota on your PRIM account. The extension also limits its own call attempts per product during the current run. Restarts and other apps using your key can still affect your allowance. By default, DashHub fetches only while a display is connected. You can turn on background updates for automations.

See [which PRIM feeds DashHub uses and when a bulk feed makes sense](docs/DATA_SOURCES.md).

## Automations

Use **When conditions become true** to trigger once when a condition changes from false to true. For the first stop or line in a widget, use the prefix `idfm.widgets.<widget-id>.items.0.`; the second uses `items.1`. Existing `idfm.slots.1.` through `idfm.slots.3.` paths still work for saved favourites.

| Field | Values |
| --- | --- |
| `departure_state` | `due` (30 s or less), `soon` (31 s to 3 min), `later`, `empty` or `unavailable`. |
| `due`, `soon` | Boolean shortcuts. Both are false without usable departure data. |
| `minutes`, `seconds_remaining` | Time to next departure, or `null` if unavailable. |
| `estimated` | `true` for an estimate, `false` for a scheduled time or `null` without a departure. |
| `next_destination`, `next_departure_at` | Destination and Unix timestamp in seconds. |
| `departures_available`, `traffic_available` | Whether the corresponding feed is usable. |
| `service_status` | `clear`, `notices`, `disrupted`, `not_covered`, `no_data` or `unknown`. |
| `disrupted` | True when an active disruption is known. False alone doesn't mean the route is clear. |

For a reminder before leaving, check `seconds_remaining <= 180` and `estimated` is true. An automation uses the server's refresh cycle, so it may not fire at exactly three minutes. Turn on **Keep automation data updated without a display** if you want it to work while no dashboard is open.

## Data and icons

This is an independent DashHub extension. It is not affiliated with or endorsed by Île-de-France Mobilités. The Île-de-France Mobilités name and official logo belong to their respective rights holder and are not covered by this repository’s licence. See the [official site and its branding terms](https://www.iledefrance-mobilites.fr/mentions-legales).

Île-de-France Mobilités supplies the [line reference data](https://prim.iledefrance-mobilites.fr/fr/jeux-de-donnees/referentiel-des-lignes) and [stop catalogue](https://data.iledefrance-mobilites.fr/explore/dataset/arrets-lignes/) under ODbL 1.0. Directions come from the [published IDFM GTFS timetable](https://transport.data.gouv.fr/resources/80921), under the [Mobility Licence](https://prim.iledefrance-mobilites.fr/fr/licences). The [stop reference](https://prim.iledefrance-mobilites.fr/fr/jeux-de-donnees/arrets) and [stop relationships](https://prim.iledefrance-mobilites.fr/fr/jeux-de-donnees/relations) connect boarding points to their stop areas. The bundled extracts were built on 7 December 2026 and remain under their source licences. A line or platform can change after the snapshot. Live results come from PRIM.

Vehicle pictograms are from [Remix Icon](https://remixicon.com/), the same icon set DashHub uses. The line numbers and letters use IDFM's published colours. See [the icon licence](REMIX-LICENSE.txt).

## Test and build

```sh
python -m pip install aiohttp
python -m unittest discover -s tests -v
node --check widget.js
python scripts/build_zip.py
```

With a built DashHub checkout, server dependencies and Playwright's Chromium:

```sh
python scripts/check_automations.py /path/to/DashHub .
python scripts/capture_screenshots.py /path/to/DashHub . docs/screenshots
```

To rebuild the direction catalogue, download the official GTFS ZIP and run `python scripts/build_directions.py IDFM-gtfs.zip`. Rebuild the other catalogues with `scripts/build_line_catalog.py`, `scripts/build_stop_catalog.py` and `python scripts/build_stop_relations.py arrets.json relations.json`.
