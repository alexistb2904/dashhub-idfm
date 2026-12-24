"""DashHub extension: departures and traffic messages from IDFM PRIM."""
import asyncio
import hashlib
import json
import math
import re
import time
import unicodedata
import zlib
from collections import Counter, defaultdict, deque
from datetime import datetime
from email.utils import parsedate_to_datetime
from functools import cache, cached_property, lru_cache
from html import unescape
from pathlib import Path
from time import monotonic

import aiohttp
from aiohttp import web
from dashhub.api import Plugin, action, field, preset

if __package__:
    from .bulk_stream import journey_stream
    from .network_plan import DAY, SOFT_LIMIT, GLOBAL_SECS, GLOBAL, LINE as LINE_PRODUCT, STOP as STOP_PRODUCT, TRAFFIC, cadence, daily_calls, plan_departures
else:
    from bulk_stream import journey_stream
    from network_plan import DAY, SOFT_LIMIT, GLOBAL_SECS, GLOBAL, LINE as LINE_PRODUCT, STOP as STOP_PRODUCT, TRAFFIC, cadence, daily_calls, plan_departures


ROOT = "https://prim.iledefrance-mobilites.fr/marketplace"
INTERVAL = 300
MAX_BODY = 2 * 1024 * 1024
PICKER_KEEP = 300
CATALOGUES = ("stop_index", "stop_search_index", "town_index", "direction_index", "line_options", "guided_routes", "quay_parents")
STOP = re.compile(r"STIF:Stop(?:Area:SP|Point:Q):[0-9]{1,14}:")
LINE = re.compile(r"STIF:Line::[A-Za-z0-9_-]{1,30}:")


LINE_ID = re.compile(r"(?:STIF:Line::|(?:line:)?IDFM:)?(C[0-9]{1,10}):?", re.IGNORECASE)


@cache
def line_catalog():
    try:
        data = json.loads(Path(__file__).with_name("line-catalog.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


@lru_cache(maxsize=512)
def line_identity(ref):
    match = LINE_ID.fullmatch(ref.strip())
    return line_catalog().get(match[1].upper()) if match else None


def obj(x):
    return x if isinstance(x, dict) else {}


def seq(x):
    return x if isinstance(x, list) else [x] if isinstance(x, dict) else []


def val(x):
    for _ in range(4):
        if isinstance(x, str):
            return x
        if isinstance(x, dict):
            x = x.get("value", x.get("Value"))
        elif isinstance(x, list) and x:
            x = x[0]
        else:
            break
    return ""


def fold(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s.lower())
                   if not unicodedata.combining(c) and c.isalnum())


def timestamp(x):
    try:
        dt = datetime.fromisoformat(val(x).replace("Z", "+00:00"))
        return round(dt.timestamp()) if dt.tzinfo else None
    except (ValueError, OverflowError, OSError):
        return None


MARKUP = re.compile(r"""<!--[\s\S]*?-->|</?[A-Za-z][A-Za-z0-9:-]*(?=[\s/>])(?:[^<>"']|"[^"]*"|'[^']*')*>""")


def plain(x, limit=280):
    return " ".join(unescape(MARKUP.sub(" ", val(x)[:4096])).split())[:limit]


class PrimError(Exception):
    def __init__(self, code, backoff=0):
        self.code, self.backoff = code, backoff
        super().__init__(code)


def delivery_error(delivery):
    error = delivery.get("ErrorCondition", delivery.get("errorCondition"))
    status = delivery.get("Status", delivery.get("status", ""))
    if not error and str(status).lower() != "false":
        return ""
    keys = {fold(k.rsplit(":", 1)[-1]) for k in obj(error)}
    if keys & {"invaliddatareferenceserror", "unknownlineerror", "capabilitynotsupportederror"}:
        return "not_covered"
    if "noinfofortopicerror" in keys:
        return "no_data"
    if "servicenotavailableerror" in keys:
        return "offline"
    if "accessnotallowederror" in keys:
        return "auth"
    return "invalid"


def deliveries(data, family):
    delivery = obj(obj(data.get("Siri", data.get("siri"))).get("ServiceDelivery",
                   obj(data.get("siri")).get("serviceDelivery")))
    raw = delivery.get(family, delivery.get(family[:1].lower() + family[1:]))
    if error := delivery_error(delivery):
        raise PrimError(error)
    if not isinstance(raw, (list, dict)) or not raw:
        raise PrimError("no_data" if family == "GeneralMessageDelivery" else "invalid")
    for item in seq(raw):
        d = obj(item)
        if error := delivery_error(d):
            raise PrimError(error)
        yield d


def departures(data, now, line="", direction=""):
    out = {}
    for d in deliveries(data, "StopMonitoringDelivery"):
        for visit in seq(d.get("MonitoredStopVisit"))[:300]:
            j = obj(obj(visit).get("MonitoredVehicleJourney"))
            call = obj(j.get("MonitoredCall"))
            line_id = val(j.get("LineRef"))
            destination = plain(call.get("DestinationDisplay") or j.get("DestinationName") or j.get("DirectionName"), 90)
            if (line and line_id.rstrip(":").casefold() != line.rstrip(":").casefold()
                    or direction and fold(direction) not in fold(destination)):
                continue
            if any(val(call.get(k)).lower() in {"cancelled", "canceled", "notserviced"}
                   for k in ("DepartureStatus", "ArrivalStatus")):
                continue
            expected = timestamp(call.get("ExpectedDepartureTime")) or timestamp(call.get("ExpectedArrivalTime"))
            aimed = timestamp(call.get("AimedDepartureTime")) or timestamp(call.get("AimedArrivalTime"))
            at = next((t for t in (expected, aimed) if t is not None), None)
            if at is None or not now - 20 <= at <= now + 86400:
                continue
            label = plain(j.get("PublishedLineName") or j.get("LineName"), 24) or line_id.strip(":").split(":")[-1]
            row = {"at": at, "line": label, "destination": destination, "estimated": expected is not None,
                   "line_ref": line_id.casefold(), "destination_ref": val(j.get("DestinationRef"))}
            ref = val(obj(j.get("FramedVehicleJourneyRef")).get("DatedVehicleJourneyRef"))
            key = (line_id, ref) if ref else (line_id, at, destination)
            if key not in out or (row["estimated"] and not out[key]["estimated"]):
                out[key] = row
    return sorted(out.values(), key=lambda row: row["at"])[:240]


def line_stops(data, now, line, direction=""):
    projection = DeparturesProjection(now, {}, {line})
    for journey in etd_journeys(data):
        projection.visit(journey)
    return projection.board(line, direction) or []


def line_status(traffic_status, traffic):
    if traffic_status != "ok":
        return traffic_status if traffic_status in ("not_covered", "no_data") else "unknown"
    if any(fold(m["channel"]) == "perturbation" for m in traffic):
        return "disrupted"
    if any(fold(m["channel"]) != "commercial" for m in traffic):
        return "notices"
    return "clear"


def messages(data, now):
    result = {}
    for d in deliveries(data, "GeneralMessageDelivery"):
        infos = d.get("InfoMessage", d.get("infoMessage"))
        cancelled = d.get("InfoMessageCancellation", d.get("infoMessageCancellation"))
        if not isinstance(infos, (list, dict)) and not cancelled:
            raise PrimError("no_data")
        if not infos and not cancelled and str(d.get("Status", d.get("status", ""))).lower() != "true":
            raise PrimError("no_data")
        for item in seq(infos)[:100]:
            item = obj(item)
            end = timestamp(item.get("ValidUntilTime", item.get("validUntilTime")))
            if end is not None and end < now:
                continue
            content = obj(item.get("Content", item.get("content")))
            raw = content.get("Message", content.get("message", item.get("Message")))
            values = [plain(obj(m).get("MessageText", obj(m).get("messageText")), 320)
                      for m in seq(raw)]
            message = next((v for v in values if v), "")
            if not message:
                continue
            channel = plain(item.get("InfoChannelRef", item.get("infoChannelRef")), 35)
            ref = val(item.get("InfoMessageIdentifier", item.get("infoMessageIdentifier"))) or message
            ident = hashlib.sha256(ref.encode()).hexdigest()[:20]
            result[ident] = {"id": ident, "text": message, "channel": channel, "until": end}
    return list(result.values())[:10]


def retry_after(header):
    try:
        seconds = int(header)
    except (TypeError, ValueError):
        try:
            seconds = math.ceil(parsedate_to_datetime(header).timestamp() - time.time())
        except (TypeError, ValueError, OverflowError, AttributeError):
            seconds = 900
    return max(300, min(seconds, 86400))


def departure_state(seconds):
    if seconds <= 30:
        return "due"
    if seconds <= 180:
        return "soon"
    return "later"


async def request(http, key, product, params):
    try:
        async with http.get(ROOT + "/" + product, params=params,
                            headers={"apikey": key, "Accept": "application/json"},
                            allow_redirects=False) as res:
            if res.status in (401, 403):
                raise PrimError("auth", 900)
            if res.status == 429:
                raise PrimError("quota", retry_after(res.headers.get("Retry-After")))
            if res.status == 404:
                raise PrimError("not_covered")
            if res.status != 200:
                raise PrimError("offline")
            body = bytearray()
            async for chunk in res.content.iter_chunked(32768):
                body.extend(chunk)
                if len(body) > MAX_BODY * (3 if product == "requete-ligne" else 1):
                    raise PrimError("invalid")
            data = json.loads(body)
            if not isinstance(data, dict):
                raise PrimError("invalid")
            return data
    except (aiohttp.ClientError, TimeoutError):
        raise PrimError("offline") from None
    except (ValueError, UnicodeError):
        raise PrimError("invalid") from None


SETTINGS = [field("key", "idfm.key", kind="secret", help="idfm.key_help"),
            field("alerts", "idfm.alerts", kind="bool", default=False),
            field("background", "idfm.background", kind="bool", default=False, help="idfm.background_help")]
ROUTE = field("route", "idfm.pick_line", kind="remote", url="/p/idfm/lines?guided=1",
              help="idfm.route_help")
TOWARDS = field("towards", "idfm.direction", kind="remote", url="/p/idfm/directions?route={route}")
STOP_ONE = field("stop", "idfm.pick_stop", kind="remote",
                 url="/p/idfm/stops?route={route}&towards={towards}&town={town}&keep={stop}")
STOP_MANY = field("stops", "idfm.pick_stops", kind="remote", multi=True,
                  url="/p/idfm/stops?route={route}&towards={towards}&town={town}")
TOWN = field("town", "idfm.town", kind="remote", url="/p/idfm/towns", advanced=True, help="idfm.town_help")
LINES = field("lines", "idfm.pick_lines", kind="remote", multi=True, url="/p/idfm/lines", help="idfm.quota_hint")
STOP_FILTER = field("lines", "idfm.pick_lines", kind="remote", multi=True, url="/p/idfm/lines",
                    advanced=True, help="idfm.stop_filter_help")
DIRECTION = field("destination", "idfm.pick_direction", advanced=True, help="idfm.direction_help")
FIELDS = {
    "departures": [ROUTE, TOWARDS, STOP_ONE, TOWN, STOP_FILTER],
    "next": [ROUTE, TOWARDS, STOP_ONE, TOWN, STOP_FILTER],
    "stops": [ROUTE, TOWARDS, STOP_MANY, TOWN, STOP_FILTER],
    "status": [LINES], "traffic": [LINES], "line": [LINES, DIRECTION],
}
CONFIG_KEYS = ("stop_query", "stop", "stops", "lines", "route", "towards", "town")

MODE = {
    "metro": ("Métro", "map-pin"), "rer": ("RER", "map-pin"), "train": ("Train", "map-pin"),
    "tram": ("Tram", "map-pin"), "bus": ("Bus", "map-pin"), "cableway": ("Câble", "map-pin"),
    "funicular": ("Funiculaire", "map-pin"),
}
STOP_MODES = {"Metro": "Métro", "RapidTransit": "RER", "LocalTrain": "Transilien",
              "Tramway": "Tram", "CableWay": "Câble", "Funicular": "Funiculaire"}


def selected(value, pattern):
    entries = value if isinstance(value, list) else [value]
    return tuple(dict.fromkeys(ref for item in entries
        if isinstance(ref := (item.get("value") if isinstance(item, dict) else item), str)
        and pattern.fullmatch(ref)))


def route_code(value):
    match = LINE_ID.fullmatch(value) if isinstance(value, str) else None
    return match[1].upper() if match else None


def to_siri(compact):
    return f"STIF:Stop{'Area:SP' if compact[0] == 'A' else 'Point:Q'}:{compact[1:]}:"


def direction_rule(code, towards, keys):
    if not isinstance(towards, str):
        return None
    selected_code, sep, head = towards.partition("|")
    if not sep or selected_code != code or head not in keys:
        return None
    stops, terminals = keys[head]
    refs = tuple(sorted(c[1:] for c in terminals))
    return head, stops, refs


def direction_matches(head, terminal_ids, row):
    raw_ref = val(row.get("destination_ref")).strip(":")
    ref = raw_ref.rsplit(":", 1)[-1]
    if raw_ref.upper().startswith(("STIF:", "IDFM:")) and ref in terminal_ids:
        return True
    destination = row.get("destination") or ""
    names = re.compile(r"(?:gare|de|du|des|rer|metro|métro|tramway)", re.IGNORECASE)
    left, right = fold(names.sub(" ", head)), fold(names.sub(" ", destination))
    return bool(left and right) and (left in right or (len(right) >= 5 and right in left))


def automation_view(slot):
    fields = ("name", "status", "traffic_status", "line_status", "service_status", "disrupted",
              "departure_state", "due", "soon", "minutes", "seconds_remaining", "estimated",
              "next_departure_at", "next_destination", "departures_available", "traffic_available")
    return {f: slot.get(f) for f in fields}


def widget_specs(deck, stops, directions):
    specs, widgets = {}, {}
    for page in deck.get("pages", []):
        for widget in page.get("widgets", []):
            variant = str(widget.get("type", "")).removeprefix("idfm.")
            wid = widget.get("id")
            if variant not in FIELDS or not wid or widget.get("type") == variant:
                continue
            legacy = widget.get("slot") is not None and not any(k in widget for k in CONFIG_KEYS)
            if legacy:
                continue
            lines = selected(widget.get("lines"), LINE)
            stop_ids = selected(widget.get("stops" if variant == "stops" else "stop"), STOP)
            direction = str(widget.get("destination") or "")[:90]
            targets = []
            if variant in ("next", "departures", "stops"):
                code = route_code(widget.get("route"))
                if code in line_catalog():
                    lines = (f"STIF:Line::{code}:",)
                    choices = directions().get(code, {})
                    rule = direction_rule(code, widget.get("towards"), choices)
                    if rule:
                        head, route_stops, terminals = rule
                        direction = (head, terminals)
                    else:
                        route_stops = {ref for refs, _ in choices.values() for ref in refs}
                        direction = ""
                    allowed = {to_siri(ref) for ref in route_stops}
                    if widget.get("towards") and not rule:
                        stop_ids = ()
                    if allowed:
                        stop_ids = tuple(ref for ref in stop_ids if ref in allowed)
                for stop in (stop_ids if variant == "stops" else stop_ids[:1]):
                    targets.append((stop, tuple(sorted(lines)), direction, False, False))
            else:
                for line in lines:
                    targets.append(("", (line,), direction, variant == "line", variant != "line"))
            keys = []
            for spec in targets:
                ident = hashlib.sha256(repr(spec).encode()).hexdigest()[:20]
                stop, lines, *_ = spec
                if stop:
                    name = stops().get(stop, ("", "", []))[0]
                    if not name:
                        original = widget.get("stops")
                        name = next((str(i.get("label") or "")[:90] for i in original
                                     if isinstance(i, dict) and i.get("value") == stop), "") if isinstance(original, list) else ""
                else:
                    line = line_identity(lines[0])
                    name = f"{MODE.get(line[1], ('', ''))[0]} {line[0]}".strip() if line else ""
                specs[ident] = (name, *spec)
                keys.append(ident)
            widgets[wid] = keys
    return specs, widgets


def canonical_line(ref):
    code = route_code(ref)
    return f"STIF:Line::{code}:" if code else ""


def exact_stop(ref):
    match = re.fullmatch(r"STIF:Stop(Area:SP|Point:Q):(\d{1,14}):?", ref, re.IGNORECASE)
    if not match:
        return ""
    return f"STIF:Stop{'Area:SP' if match[1].casefold() == 'area:sp' else 'Point:Q'}:{match[2]}:"


def etd_journeys(data):
    for delivery in deliveries(data, "EstimatedTimetableDelivery"):
        frames = delivery.get("EstimatedJourneyVersionFrame", delivery.get("estimatedJourneyVersionFrame"))
        for frame in seq(frames):
            yield from seq(obj(frame).get("EstimatedVehicleJourney", obj(frame).get("estimatedVehicleJourney")))


class DeparturesProjection:
    def __init__(self, now, wanted, whole, unfiltered=()):
        self.now, self.wanted, self.whole = now, wanted, whole
        self.unfiltered = frozenset(unfiltered)
        self.lines = defaultdict(dict)
        self.board_counts = defaultdict(int)
        self.retained = self.retained_rows = 0

    def visit(self, journey):
        j = obj(journey)
        line = canonical_line(val(j.get("LineRef")))
        if not line or (not self.unfiltered and line not in self.wanted and line not in self.whole):
            return
        expected = self.wanted.get(line, set())
        wide = line in self.whole
        table = self.lines.get(line)
        calls = j.get("EstimatedCalls", j.get("estimatedCalls"))
        if isinstance(calls, dict):
            calls = calls.get("EstimatedCall", calls.get("estimatedCall", calls))
        for call in seq(calls):
            c = obj(call)
            ref = exact_stop(val(c.get("StopPointRef")))
            if not ref or (not wide and ref not in expected and ref not in self.unfiltered):
                continue
            at = next((stamp for k in ("ExpectedDepartureTime", "AimedDepartureTime",
                                      "ExpectedArrivalTime", "AimedArrivalTime")
                       if (stamp := timestamp(c.get(k))) is not None), None)
            if at is None or not self.now - 20 <= at <= self.now + 86400:
                continue
            if table is None:
                table = self.lines[line]
            if ref not in table:
                if self.retained >= 24000:
                    continue
                if wide and ref not in expected and ref not in self.unfiltered:
                    if self.board_counts[line] >= 300:
                        continue
                    self.board_counts[line] += 1
                self.retained += 1
            item = table.setdefault(ref, {"id": ref, "name": "", "departures": {}, "truncated": False})
            if name := plain(c.get("StopPointName"), 90):
                item["name"] = name
            if (str(j.get("Cancellation", "")).casefold() == "true"
                    or str(c.get("Cancellation", "")).casefold() == "true"
                    or val(c.get("DepartureBoardingActivity")).casefold() == "noboarding"
                    or any(val(c.get(k)).casefold() in {"departed", "missed", "notexpected"}
                           for k in ("DepartureStatus", "ArrivalStatus"))):
                continue
            rows = departures({"Siri": {"ServiceDelivery": {"StopMonitoringDelivery": {
                "MonitoredStopVisit": {"MonitoredVehicleJourney": {**j, "MonitoredCall": c}}
            }}}}, self.now)
            if not rows:
                continue
            row = rows[0]
            row["line_ref"] = line.casefold()
            journey_id = val(obj(j.get("FramedVehicleJourneyRef")).get("DatedVehicleJourneyRef") or j.get("DatedVehicleJourneyRef"))
            ident = (row["at"], row["destination"], journey_id)
            group = fold(row["destination"]) or row["destination_ref"]
            buckets = item["departures"]
            if group not in buckets and len(buckets) >= 16:
                item["truncated"] = True
                continue
            found = buckets.setdefault(group, {})
            if ident not in found:
                if len(found) < 8:
                    if self.retained_rows >= 70000:
                        item["truncated"] = True
                        continue
                    self.retained_rows += 1
                found[ident] = row
                if len(found) > 8:
                    del found[max(found)]
            elif row["estimated"]:
                found[ident] = row

    @staticmethod
    def _rows(slot):
        return [r for bucket in slot["departures"].values() for r in bucket.values()]

    def stop(self, ref, requirements, broad=False):
        rows = []
        for line, alternatives in requirements.items():
            table = self.lines.get(line, {})
            if ref in table:
                candidates = (ref,)
            elif alternatives and all(x in table for x in alternatives):
                candidates = alternatives
            else:
                return None
            if any(table[k]["truncated"] for k in candidates):
                return None
            rows.extend(r for k in candidates for r in self._rows(table[k]))
        if broad:
            for line, table in self.lines.items():
                if line not in requirements and ref in table:
                    if table[ref]["truncated"]:
                        return None
                    rows.extend(self._rows(table[ref]))
        return sorted(rows, key=lambda row: row["at"])

    def board(self, line, direction=""):
        if line not in self.lines or not self.lines[line]:
            return None
        result = []
        for ref, slot in self.lines[line].items():
            rows = sorted((v for v in self._rows(slot)
                           if not direction or fold(direction) in fold(v["destination"])), key=lambda row: row["at"])
            if rows:
                result.append({"id": ref, "name": slot["name"], "departures": [
                    {k: v for k, v in row.items() if k not in ("line_ref", "destination_ref")} for row in rows[:6]]})
        return sorted(result, key=lambda entry: (fold(entry["name"] or entry["id"]), entry["id"]))


async def request_projection(http, key, projection):
    try:
        async with http.get(ROOT + "/" + GLOBAL, params={"LineRef": "ALL"},
                            headers={"apikey": key, "Accept": "application/json", "Accept-Encoding": "gzip"},
                            timeout=aiohttp.ClientTimeout(total=40, sock_read=12), allow_redirects=False) as res:
            if res.status in (401, 403):
                raise PrimError("auth", 900)
            if res.status == 429:
                raise PrimError("quota", retry_after(res.headers.get("Retry-After")))
            if res.status == 404:
                raise PrimError("not_covered")
            if res.status != 200:
                raise PrimError("offline")
            checked = 0
            async for j in journey_stream(res.content.iter_chunked(65536)):
                projection.visit(j)
                checked += 1
                if checked % 200 == 0:
                    await asyncio.sleep(0)
            if not projection.retained:
                raise PrimError("not_covered", 600)
            return projection
    except (aiohttp.ClientError, TimeoutError):
        raise PrimError("offline") from None
    except (ValueError, UnicodeError):
        raise PrimError("invalid") from None


class IDFM(Plugin):
    id = "idfm"
    name = "idfm.name"
    description = "idfm.description"
    icon = "clock"
    opt_in = True
    private_storage = True
    interval = 20
    always = True
    reads = ()
    settings = SETTINGS
    credits = [("Île-de-France Mobilités · PRIM", "https://prim.iledefrance-mobilites.fr/")]
    kinds = (("departures", "clock", 6, 4), ("traffic", "bell", 6, 4),
             ("next", "clock", 4, 3), ("stops", "map-pin", 7, 5),
             ("status", "alert", 4, 3), ("line", "list", 8, 6))
    widgets = [
        dict(type=f"idfm.{k}", label=f"idfm.{k}", icon=icon, w=w, h=h,
             fields=FIELDS[k])
        for k, icon, w, h in kinds
    ]
    presets = [preset(f"idfm.{k}", icon, f"idfm.{k}", w=w, h=h) for k, icon, w, h in kinds]

    async def start(self):
        self._lock = asyncio.Lock()
        self._picked = -PICKER_KEEP
        self._placed = None, ({}, {})
        self._cache = {}
        self._gate = {}
        self._blocked = {}
        self._seen = {}
        self._snapshot = None
        self._request_offset = self._fallback_offset = 0
        self._coverage_cache = None, {}
        self._daily = defaultdict(deque)
        self._network_plan = {}
        self._effective_forecast = {}
        self._bursts = defaultdict(deque)

    async def stop(self):
        self._release()

    def _release(self):
        for name in CATALOGUES:
            self.__dict__.pop(name, None)
        line_catalog.cache_clear()

    async def configure(self):
        self._seen.clear()
        self._cache.clear()
        self._gate.clear()
        self._blocked.clear()
        self._bursts.clear()
        self.refresh()

    def status(self):
        return None if self.config.get("key") else self.t("idfm.missing_key")

    @action("refresh", "idfm.refresh", icon="clock")
    async def refresh_departures(self):
        self.refresh()

    @cached_property
    def stop_index(self):
        stops = {}
        for file in sorted(Path(__file__).with_name("stop-catalog").glob("*.json.gz")):
            for ref, name, town, modes in json.loads(zlib.decompress(file.read_bytes(), 31)):
                stops[ref] = (name, town, modes)
        return stops

    @cached_property
    def stop_search_index(self):
        return [(fold(name + " " + town), fold(name), ref, name, town, modes)
                for ref, (name, town, modes) in self.stop_index.items()]

    def routes(self):
        return [("GET", "lines", self.lines), ("GET", "directions", self.directions),
                ("GET", "stops", self.stops), ("GET", "towns", self.towns)]

    @cached_property
    def line_options(self):
        path = Path(__file__).with_name("line-details.json.gz")
        details = json.loads(zlib.decompress(path.read_bytes(), 31)) if path.is_file() else {}
        modes = {k: i for i, k in enumerate(MODE)}
        rows = sorted(line_catalog().items(), key=lambda row: (
            modes.get(row[1][1], 99), int(n[0]) if (n := re.findall(r"^\d+", row[1][0])) else 99999,
            row[1][0], row[0]))
        names = {}
        for _, (label, mode, *_colors) in rows:
            names[(mode, label)] = names.get((mode, label), 0) + 1
        options = []
        for ref, (label, mode, *_colors) in rows:
            mode_name, icon = MODE.get(mode, ("", "map-pin"))
            network, route = details.get(ref, ("", ""))
            duplicate = names[(mode, label)] > 1
            suffix = (" · " + network) if duplicate and network else ""
            options.append({"value": f"STIF:Line::{ref}:", "label": f"{mode_name} {label}{suffix}".strip(),
                            "icon": icon, "hint": route or network})
        return options

    @cached_property
    def direction_index(self):
        index = {}
        for file in sorted(Path(__file__).with_name("direction-catalog").glob("*.json.gz")):
            index.update(json.loads(zlib.decompress(file.read_bytes(), 31)))
        return index

    @cached_property
    def town_index(self):
        index = defaultdict(list)
        for ref, (_name, town, _modes) in self.stop_index.items():
            if town:
                index[town].append(ref)
        return index

    @cached_property
    def guided_routes(self):
        options = []
        for option in self.line_options:
            code = route_code(option["value"])
            directions = self.direction_index.get(code)
            if not directions:
                continue
            label, mode, *_ = line_catalog()[code]
            term = " · ".join(sorted(directions, key=lambda x: -len(directions[x][0]))[:2])
            name = option["label"]
            if mode == "metro":
                name = f"M{label.lower().replace('b', ' bis')}"
            options.append({**option, "label": name, "full": option["label"], "hint": term})
        return options

    async def lines(self, req):
        self._picked = monotonic()
        if req and req.query.get("guided") == "1":
            return web.json_response([{"value": "", "label": self.t("idfm.no_selected_line")}, *self.guided_routes])
        return web.json_response(self.line_options)

    async def directions(self, req):
        self._picked = monotonic()
        code = route_code(req.query.get("route"))
        choices = self.direction_index.get(code, {}) if code else {}
        if not choices:
            return web.json_response([])
        return web.json_response([
            {"value": f"{code}|{head}", "label": head, "icon": "external"}
            for head in sorted(choices, key=lambda x: (-len(choices[x][0]), fold(x)))] +
            [{"value": "", "label": self.t("idfm.all_directions")}])

    async def towns(self, _req):
        self._picked = monotonic()
        return web.json_response([{"value": town, "label": town, "icon": "map-pin"}
                                  for town in sorted(self.town_index, key=fold)])

    async def stops(self, req):
        self._picked = monotonic()
        code = route_code(req.query.get("route"))
        choices = self.direction_index.get(code, {}) if code else {}
        rule = direction_rule(code, req.query.get("towards"), choices)
        town = req.query.get("town", "")
        keep = req.query.get("keep", "")
        query = fold(req.query.get("q", "")[:80])
        if not choices and not town and len(query) < 2 and not keep:
            return web.json_response([])
        hints = defaultdict(list)
        if choices:
            for head, (refs, _ends) in choices.items():
                if not rule or rule[0] == head:
                    for ref in refs:
                        hints[to_siri(ref)].append(head)
            candidates = hints
        elif town:
            candidates = self.town_index.get(town, [])
        elif len(query) >= 2:
            candidates = (ref for combined, _normal, ref, *_ in self.stop_search_index if query in combined)
        else:
            candidates = [keep]
        if keep and not choices and not town and len(query) >= 2:
            candidates = dict.fromkeys([keep, *candidates])
        results = []
        for ref in candidates:
            entry = self.stop_index.get(ref)
            if not entry:
                continue
            name, town_name, modes = entry
            label = f"{name} · {town_name}" if town_name else name
            kind = ", ".join(sorted({STOP_MODES.get(m, m) for m in modes if m}))
            hint = " / ".join(hints[ref][:3]) if ref in hints else kind
            normal = fold(name)
            rank = -1 if ref == keep else 0 if normal == query else 1 if normal.startswith(query) else 2
            results.append((rank, normal, ref, label, hint))
        options = [{"value": ref, "label": label, "hint": hint, "icon": "map-pin"}
                   for _, _, ref, label, hint in sorted(results)]
        if query:
            return web.json_response(options[:100])
        if "keep" in req.query and options:
            options.insert(0, {"value": "", "label": self.t("idfm.no_selected_stop")})
        return web.json_response(options)

    async def _fetch(self, key, product, params, parser, now, allow_fetch=True):
        cache_key = (product, tuple(sorted(params.items())))
        cached = self._cache.get(cache_key)
        digest = hashlib.sha256(key.encode()).digest()
        blocked = self._blocked.get((product, digest), (0, ""))
        if blocked[0] > now:
            return cached, blocked[1]
        mono = monotonic()
        gate = self._gate.get(cache_key)
        refresh = GLOBAL_SECS if product == GLOBAL else INTERVAL
        if gate and mono - gate[0] < refresh:
            return cached, gate[1]
        if not allow_fetch:
            return cached, gate[1] if gate else "pending"
        self._gate[cache_key] = (mono, "offline")
        try:
            if product == GLOBAL:
                result = await request_projection(self.http, key, parser())
            else:
                result = parser(await request(self.http, key, product, params))
            record = (now, result)
            self._cache[cache_key] = record
            self._gate[cache_key] = (mono, "")
            return record, ""
        except PrimError as e:
            self._gate[cache_key] = (mono, e.code)
            if e.backoff:
                self._blocked[(product, digest)] = (now + e.backoff, e.code)
            return cached, e.code

    async def _slot(self, name, stop, lines, direction, whole, traffic, key, now, paused, alerts,
                    shared_stop=None, shared_board=None):
        slot = {"name": name[:70], "departures": [], "traffic": [], "updated": None,
                "traffic_updated": None, "status": "unconfigured", "traffic_status": "no_line",
                "disrupted": False, "minutes": None, "seconds_remaining": None,
                "departure_state": "unavailable", "due": False, "soon": False,
                "departures_available": False, "traffic_available": False,
                "estimated": None, "next_departure_at": None, "next_destination": None}
        line = lines[0] if lines else ""
        slot.update(line_ref=line, identity=line_identity(line), line_updated=None, line_status="line_disabled", line_board=[],
                    service_status="unknown", direction=direction[0] if isinstance(direction, tuple) else direction[:90])
        if not stop and not line:
            return slot
        if (stop and not STOP.fullmatch(stop)) or any(not LINE.fullmatch(ref) for ref in lines) or (isinstance(direction, str) and len(direction) > 90):
            slot.update(status="bad_ref", traffic_status="bad_ref", line_status="bad_ref")
            return slot
        if not key:
            slot.update(status="missing_key", traffic_status="missing_key", line_status="missing_key")
            return slot
        if paused:
            slot.update(status="paused", traffic_status="paused", line_status="paused")
            return slot
        if stop:
            record, error = shared_stop or (None, "")
            if not record or (error and error != "pending"):
                fallback_record, fallback_error = await self._fetch(
                    key, STOP_PRODUCT, {"MonitoringRef": stop}, None, now, allow_fetch=False)
                if shared_stop is None or (fallback_record and (not record or fallback_record[0] >= record[0])):
                    record, error = fallback_record, fallback_error
            slot["status"] = error or "empty"
            if record:
                slot["updated"], raw = record
                healthy = not error and now - slot["updated"] <= 720
                slot["departures_available"] = healthy
                if healthy:
                    slot["departure_state"] = "empty"
                filter_refs = {x.rstrip(":").casefold() for x in lines}
                filtered = [row for row in raw if (not lines or row["line_ref"].rstrip(":") in filter_refs)
                            and (not direction or (direction_matches(*direction, row) if isinstance(direction, tuple)
                                                   else fold(direction) in fold(row["destination"])))
                            and row["at"] >= now - 20]
                slot["departures"] = [{**{k: v for k, v in row.items() if k not in ("line_ref", "destination_ref")},
                                       "identity": line_identity(row["line_ref"] or line)}
                                      for row in filtered[:6]]
                if filtered and healthy:
                    departure = filtered[0]
                    seconds = max(0, departure["at"] - now)
                    urgency = departure_state(seconds)
                    slot.update(status="ok", minutes=math.ceil(seconds / 60), seconds_remaining=seconds,
                                departure_state=urgency, due=urgency == "due", soon=urgency == "soon",
                                estimated=departure["estimated"], next_departure_at=departure["at"],
                                next_destination=departure["destination"] or None)
        if line and traffic:
            record, error = await self._fetch(key, "general-message", {"LineRef": line},
                lambda data: messages(data, now), now, allow_fetch=False)
            slot["traffic_status"] = error or "ok"
            slot["service_status"] = line_status(slot["traffic_status"], [])
            if record:
                slot["traffic_updated"], raw = record
                slot["traffic"] = [m for m in raw if m["until"] is None or m["until"] >= now]
                disruptive = {m["id"]: m for m in slot["traffic"] if fold(m["channel"]) == "perturbation"}
                slot["traffic_available"] = not error and now - slot["traffic_updated"] <= 720
                if slot["traffic_available"]:
                    slot["disrupted"] = bool(disruptive)
                    slot["service_status"] = line_status(slot["traffic_status"], slot["traffic"])
                    first = line not in self._seen
                    seen = self._seen.setdefault(line, set())
                    if alerts and not first:
                        for ident in sorted(set(disruptive) - seen)[:3]:
                            self.notify(self.t("idfm.traffic"), disruptive[ident]["text"], kind="attention")
                    if len(seen) > 256:
                        seen.clear()
                    seen.update(disruptive)
        if whole and line:
            record, error = shared_board or (None, "")
            if record:
                slot["line_updated"], slot["line_board"] = record
            else:
                old, narrow_error = await self._fetch(key, LINE_PRODUCT, {"LineRef": line},
                                                      None, now, allow_fetch=False)
                if old:
                    slot["line_updated"], projection = old
                    board = projection.board(line, direction)
                    slot["line_board"] = board or []
                    error = narrow_error or ("not_covered" if board is None else "")
                elif shared_board is None:
                    error = narrow_error
            slot["line_status"] = error or ("ok" if slot["line_board"] else "empty")
        elif whole:
            slot["line_status"] = "no_line"
        return slot

    @cached_property
    def quay_parents(self):
        rows = {}
        for file in sorted(Path(__file__).with_name("stop-relations").glob("*.json.gz")):
            for quay, areas in json.loads(zlib.decompress(file.read_bytes(), 31)):
                rows[quay] = areas
        return rows

    def _expected(self, watched):
        watched = frozenset(watched)
        if self._coverage_cache[0] == watched:
            return self._coverage_cache[1]
        match = {ref: defaultdict(set) for ref in watched}
        if watched:
            for code, directions in self.direction_index.items():
                line = f"STIF:Line::{code}:"
                for member in {ref for refs, _ in directions.values() for ref in refs}:
                    ref = to_siri(member)
                    if ref in match:
                        match[ref][line].add(ref)
                    if member.startswith("Q"):
                        for area in self.quay_parents.get(member[1:], ()):
                            parent = to_siri("A" + area)
                            if parent in match:
                                match[parent][line].add(ref)
        self._coverage_cache = watched, match
        return match

    def _line_request(self, line, wanted, wide, now):
        def parse(data):
            projected = DeparturesProjection(now, {line: wanted}, {line} if wide else set())
            for journey in etd_journeys(data):
                projected.visit(journey)
            return projected
        return parse

    async def _collect(self, requests, key, now, remaining, cursor, totals=None):
        if not requests or not remaining:
            return remaining, cursor
        keys = list(requests)
        start = cursor % len(keys)
        examined = 0
        deferred = None
        batch = []
        totals = totals or Counter(product for product, _, _ in keys)
        mono = monotonic()
        digest = hashlib.sha256(key.encode()).digest()
        for p in list(self._daily):
            marks = self._daily[p]
            while marks and mono - marks[0] >= DAY:
                marks.popleft()
            if not marks:
                self._daily.pop(p)

        while examined < len(keys) and remaining:
            request_key = keys[(start + examined) % len(keys)]
            examined += 1
            product, param, ref = request_key
            if self._blocked.get((product, digest), (0, ""))[0] > now:
                continue
            attempt = self._gate.get((product, ((param, ref),)))
            if attempt and mono - attempt[0] < cadence(product, totals[product], INTERVAL):
                continue
            day = self._daily[(product, digest)]
            if len(day) >= SOFT_LIMIT:
                continue
            burst = self._bursts[product]
            while burst and mono - burst[0] >= 1:
                burst.popleft()
            if len(burst) >= 4:
                if deferred is None:
                    deferred = (start + examined - 1) % len(keys)
                continue
            burst.append(mono)
            day.append(mono)
            batch.append(self._fetch(key, product, {param: ref}, requests[request_key], now))
            remaining -= 1
        if batch:
            await asyncio.gather(*batch)
        return remaining, deferred if deferred is not None else (start + examined) % len(keys)

    async def _resolve_shared(self, key, now, scopes, plan, expected):
        for _, stop, lines, direction, whole, _ in scopes:
            if stop and stop in plan.stop_source:
                product, required = plan.stop_source[stop]
                ref = "ALL" if product == GLOBAL else required[0]
                record, error = await self._fetch(key, product, {"LineRef": ref}, None, now, allow_fetch=False)
                if record and now - record[0] <= 720:
                    requirements = {line: expected.get(stop, {}).get(line, ()) for line in (lines or required)}
                    rows = record[1].stop(stop, requirements, broad=not lines)
                    direction_seen = not direction or not rows or any(
                        direction_matches(*direction, r) if isinstance(direction, tuple)
                        else fold(direction) in fold(r["destination"]) for r in rows)
                    if rows is not None and direction_seen:
                        yield ("stop", (stop, lines)), ((record[0], rows), error)
                        continue
                yield ("stop", (stop, lines)), (None, error or "not_covered")
            if whole and lines and plan.line_source.get(lines[0]) == GLOBAL:
                record, error = await self._fetch(key, GLOBAL, {"LineRef": "ALL"}, None, now, allow_fetch=False)
                if record and now - record[0] <= 720:
                    board = record[1].board(lines[0], direction)
                    if board is not None:
                        yield ("board", (lines[0], direction)), ((record[0], board), error)
                        continue
                yield ("board", (lines[0], direction)), (None, error or "not_covered")

    async def poll(self):
        async with self._lock:
            cfg = dict(self.config)
            key = str(cfg.get("key") or "").strip()
            paused = cfg.get("background") is not True and not getattr(self.host, "clients", True)
            now = int(time.time())
            deck = getattr(self.host, "deck", None) or {}
            mine = json.dumps([w for page in deck.get("pages", []) for w in page.get("widgets", []) if str(w.get("type", "")).startswith("idfm.")])
            if mine != self._placed[0]:
                self._placed = mine, widget_specs(deck, lambda: self.stop_index, lambda: self.direction_index)
            targets, widgets = self._placed[1]
            legacy = {}
            for i in range(1, 4):
                stop, line, direction, name = (str(cfg.get(f"{k}{i}") or "").strip()
                                                for k in ("stop", "line", "direction", "name"))
                legacy[str(i)] = (name, stop, (canonical_line(line) or line,) if line else (), direction,
                                  bool(cfg.get(f"whole{i}")), True)
            scopes = tuple(spec for spec in (*legacy.values(), *targets.values())
                           if (not spec[1] or STOP.fullmatch(spec[1]))
                           and all(LINE.fullmatch(ref) for ref in spec[2])
                           and (not isinstance(spec[3], str) or len(spec[3]) <= 90))
            stops = {stop for _, stop, _, _, _, _ in scopes if stop}
            initial = plan_departures(scopes, lambda _stop: ())
            may_share = bool(initial.stop_source) or max(initial.forecast.values()) > SOFT_LIMIT
            expected = (await asyncio.to_thread(self._expected, stops)
                        if may_share and stops and key and not paused else {})
            plan = plan_departures(scopes, lambda stop: expected.get(stop, ()))
            self._network_plan = plan.forecast
            whole = set(plan.line_source)
            wanted = defaultdict(set)
            for stop, (_, lines) in plan.stop_source.items():
                for line in lines:
                    wanted[line].add(stop)
                    wanted[line].update(expected.get(stop, {}).get(line, ()))

            requests = {}
            if plan.global_active:
                broad = {stop for _, stop, lines, *_ in scopes if stop in plan.stop_source and not lines}
                requests[(GLOBAL, "LineRef", "ALL")] = lambda: DeparturesProjection(now, wanted, whole, broad)
            wide = {line for line, product in plan.line_source.items() if product == LINE_PRODUCT}
            for _, stop, lines, _, line_board, traffic in scopes:
                if stop:
                    chosen = plan.stop_source.get(stop)
                    if not chosen:
                        requests[(STOP_PRODUCT, "MonitoringRef", stop)] = lambda data: departures(data, now)
                    elif chosen[0] == LINE_PRODUCT:
                        shared = chosen[1][0]
                        requests[(LINE_PRODUCT, "LineRef", shared)] = self._line_request(
                            shared, wanted[shared], shared in wide, now)
                if lines and traffic:
                    requests[(TRAFFIC, "LineRef", lines[0])] = lambda data: messages(data, now)
                if lines and line_board and lines[0] in wide:
                    line = lines[0]
                    requests[(LINE_PRODUCT, "LineRef", line)] = self._line_request(
                        line, wanted[line], True, now)

            shared = {}
            fallback = {}
            if key and not paused:
                remaining, self._request_offset = await self._collect(requests, key, now, 8, self._request_offset)
                shared = {k: v async for k, v in self._resolve_shared(key, now, scopes, plan, expected)}
                for (kind, config), (record, error) in shared.items():
                    if record:
                        continue
                    if error not in {"not_covered", "no_data", "invalid", "offline"}:
                        continue
                    ref = config[0]
                    if kind == "stop":
                        req = (STOP_PRODUCT, "MonitoringRef", ref)
                        if req not in requests:
                            fallback[req] = lambda data: departures(data, now)
                    else:
                        fallback[(LINE_PRODUCT, "LineRef", ref)] = self._line_request(ref, set(), True, now)
                combined = {**requests, **fallback}
                count = Counter(req[0] for req in combined)
                remaining, self._fallback_offset = await self._collect(
                    fallback, key, now, remaining, self._fallback_offset, count)
            else:
                combined = requests

            self._effective_forecast = {
                product: daily_calls(count, cadence(product, count, INTERVAL))
                for product, count in Counter(item[0] for item in combined).items()
            }

            async def render(spec):
                _, stop, lines, direction, whole, _ = spec
                dep = shared.get(("stop", (stop, lines)))
                board = shared.get(("board", (lines[0], direction))) if whole and lines else None
                return await self._slot(*spec, key, now, paused, bool(cfg.get("alerts")), dep, board)

            visible = {ident: await render(spec) for ident, spec in targets.items()}
            slots = {ident: await render(spec) for ident, spec in legacy.items()}
            active = {(product, ((param, ref),)) for product, param, ref in combined}
            active_alerts = {ref for product, _, ref in combined if product == TRAFFIC}
            self._cache = {k: v for k, v in self._cache.items() if k in active or k[0] == STOP_PRODUCT
                           and k[1][0][1] in stops and now - v[0] <= 720}
            self._gate = {k: v for k, v in self._gate.items() if k in active or monotonic() - v[0] < INTERVAL}
            self._seen = {k: v for k, v in self._seen.items() if k in active_alerts}
            payload = {"slots": slots, "targets": visible, "widgets": {
                k: {"targets": refs, "items": [automation_view(visible[ref]) for ref in refs]}
                for k, refs in widgets.items()}}
            if monotonic() - self._picked >= PICKER_KEEP:
                self._release()
            if payload != self._snapshot:
                self._snapshot = payload
                return payload
            return None
