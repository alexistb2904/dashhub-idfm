# Which IDFM feed should DashHub use?

Checked 7 December 2026 against [PRIM's published offer](https://prim.iledefrance-mobilites.fr/fr/notre-offre). These are PRIM's allowances, not limits on how many widgets can be added. Live endpoints require a PRIM key. Static catalogues are separate from live coverage.

| What we need | Product | Default daily quota | Best use |
| --- | --- | ---: | --- |
| All next departures at one stop | [StopMonitoring](https://prim.iledefrance-mobilites.fr/fr/apis/idfm-ivtr-requete_unitaire), `/marketplace/stop-monitoring?MonitoringRef=…` | 1,000; 5/s | One response per physical point or stop area. Share it across widgets and filter line and direction locally. |
| Departures on one whole line | [Line query](https://prim.iledefrance-mobilites.fr/fr/apis/idfm-ivtr-requete_ligne), `/marketplace/requete-ligne?LineRef=…` | 1,000 | A line board, or multiple boards on the same line **if** all their requested boarding points exist in this feed. It doesn't replace an all-lines station board. |
| Departures across the network | [Global EstimatedTimetable](https://prim.iledefrance-mobilites.fr/fr/apis/idfm-ivtr-requete_globale), `/marketplace/estimated-timetable?LineRef=ALL` | 1,000; 5/s | A large dashboard with many independent stops and lines. PRIM says it updates once per minute and the response is large and compressed. Global still means only the part of the network in that feed. |
| Line or stop traffic messages | [GeneralMessage](https://prim.iledefrance-mobilites.fr/fr/apis/idfm-ivtr-info_trafic), `/marketplace/general-message` | 1,000; 5/s | A few line status or notice widgets. Use the line ref or stop ref, not both in one request. The [screen-message documentation](https://prim.iledefrance-mobilites.fr/fr/aide-et-contact/documentation/prise-en-main-des-api/api-information-trafic-travaux/api-messages-affiches-sur-les-ecrans) also documents `LineRef=ALL`. The scope is what participating providers send to the screen-message feed. |
| Incidents and works across the network | [Bulk disruptions](https://prim.iledefrance-mobilites.fr/fr/apis/idfm-disruptions_bulk) | 1,000; 5/s | The first bulk feed I'd test. It carries impacts, severity and application periods. Test the authenticated endpoint and what line IDs it covers before using it as a status feed. |
| Rich detail on a line incident | [Navitia line reports v2](https://prim.iledefrance-mobilites.fr/fr/jeux-de-donnees/idfm-navitia-line_reports-v2) | 4,000 | On-demand incident details or an alternative line-level source. It is paginated, with up to 100 results per page. No reason to fetch it for every widget tick. |
| Search, directions and labels | [Line data](https://prim.iledefrance-mobilites.fr/fr/jeux-de-donnees/referentiel-des-lignes), [stops and lines](https://data.iledefrance-mobilites.fr/explore/dataset/arrets-lignes/) and [GTFS](https://transport.data.gouv.fr/resources/80921) | No live requests for bundled data | Build catalogues before release. Search and join them locally. Scheduled service and route badges don't establish live coverage. |

PRIM also lists one-off services for route planning, timetables, stop areas, and line identifiers and imagery. ICAR (stop reference) is 100 requests per day; ILICO (line reference) and IBOO (planned service) are 10 per day each; line icon generation is 50 per day on the default plan. These are useful to refresh a catalogue, not to power a countdown. Maps, accessibility and vehicle positions are separate features. They should not be polled just to show a countdown or incident.

## What I'd ship

**Departures:** normal dashboards use per-stop requests with a shared cache. Four distinct stops on the same line can use one line request; a line board already on the dashboard also makes the line feed available to other widgets. A new line at an already cached stop does not require another request.

**Traffic:** start by testing the dedicated bulk disruptions feed for multi-line setups. Keep just the active incidents that touch watched lines. No matching incident in a bulk response isn't enough to mark an unverified line clear. For the existing screen feed, distinguish supported responses with no active message, explicit unsupported or unrecognized references, and a response that has no data. [SIRI France](https://normes.transport.data.gouv.fr/normes/siri/profil-france/) treats a missing topic's data separately from a successful delivery.

**Many stops:** when the normal cadence would exceed 960 daily calls for either arrivals product, the extension switches eligible sources to global EstimatedTimetable. It requests compressed data and reads one journey at a time. It keeps only departures for watched stops or line boards, and bounds the body, read time, and retained rows. If no counterpart for a stop or line was returned, a targeted fallback can fill that gap. Planned coverage comes from the IDFM catalogue; a matching stop or its verified boarding points must also be present in the feed. A 429 or an authorization error does not fan out into new fallback requests. The switch itself generates no notification.

**What hasn't been verified:** first-party documentation and simulated responses cover the planner and parser. No authenticated production sample was available for estimating response bytes, confirming each line's usable coverage, or verifying actual refresh latency.

## Quota and data cost

- A five-minute poll uses 288 calls per day for each unique feed key if DashHub runs all day. Three keys use 864; four would use 1,152. At eight hours a day the same rate uses 96 per key. The extension slows the cadence as the number of sources grows.
- Global at one call per minute would use 1,440 calls in 24 hours, above the default quota. One call every two minutes is 720 per day. At that cadence, **each 1 MiB per response means 720 MiB per day** of incoming data. That is an example, not a measured PRIM payload.
- At equal freshness, compare the measured compressed bytes of one bulk response with the combined bytes of the narrow responses it actually replaces. One request can still use more bandwidth and CPU than several narrow requests.
- Check peak and off-peak compressed bytes, decode time, peak RSS, live coverage and update age using an authorized account before choosing a cutoff. See [PRIM's bulk-feed guidance](https://prim.iledefrance-mobilites.fr/fr/aide-et-contact/documentation/donnees-disponibles/api/bonnes-pratiques-dutilisation-des-api). Honor rate-limit responses and don't double-fetch the same scope from two products on every cycle.

## What we measured

No authenticated PRIM traffic was captured. A Linux x86-64 VM (AMD EPYC 9V74, Python 3.12.16) processed a **synthetic** SIRI timetable with 120,000 stop calls. It kept the same 1,800 calls for three lines in both tests. The input was 12,997,726 bytes uncompressed and 373,370 bytes with gzip. These are medians of five fresh processes, with local input and no network time.

| Parser | Time | Peak process RSS |
| --- | ---: | ---: |
| Decode the full JSON, then filter | 78 ms | 71.3 MiB |
| Stream one journey at a time, then filter | 100 ms | 14.8 MiB |

Streaming used about 79% less peak memory in this fixture. It took a little longer and received exactly the same bytes. This shows why we wouldn't store the network in memory; it doesn't tell us the real PRIM response size or whether the bulk option should be enabled for a given setup.

To reproduce on Linux: install `ijson` in a separate test environment and run `python scripts/bench_bulk.py`. The extension itself does not install or use this benchmark dependency.
