"""DashHub extension: departures and traffic messages from IDFM PRIM."""
import asyncio
import hashlib
import html
import json
import math
import re
import time
import unicodedata
from datetime import datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path

import aiohttp
from dashhub.api import Plugin, action, field, preset

ROOT = "https://prim.iledefrance-mobilites.fr/marketplace"
INTERVAL = 300
MAX_BODY = 2 * 1024 * 1024
STOP = re.compile(r"STIF:Stop(?:Area:SP|Point:Q):[0-9]{1,14}:")
LINE = re.compile(r"STIF:Line::[A-Za-z0-9_-]{1,30}:")


LINE_ID = re.compile(r"(?:STIF:Line::|(?:line:)?IDFM:)?(C[0-9]{1,10}):?", re.IGNORECASE)


def load_line_catalog():
    try:
        data = json.loads(Path(__file__).with_name("line-catalog.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


LINE_CATALOG = load_line_catalog()


def line_identity(ref):
    match = LINE_ID.fullmatch(ref.strip())
    return LINE_CATALOG.get(match[1].upper()) if match else None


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


class Plain(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def plain(x, limit=280):
    p = Plain()
    p.feed(val(x)[:4096])
    p.close()
    return " ".join(html.unescape(" ".join(p.parts)).split())[:limit]


class PrimError(Exception):
    def __init__(self, code, backoff=0):
        self.code, self.backoff = code, backoff
        super().__init__(code)


def deliveries(data, family):
    delivery = obj(obj(data.get("Siri", data.get("siri"))).get("ServiceDelivery",
                   obj(data.get("siri")).get("serviceDelivery")))
    raw = delivery.get(family, delivery.get(family[:1].lower() + family[1:]))
    if str(delivery.get("Status", delivery.get("status", ""))).lower() == "false" or not isinstance(raw, (list, dict)):
        raise PrimError("invalid")
    for d in seq(raw):
        d = obj(d)
        if str(d.get("Status", d.get("status", ""))).lower() == "false" or d.get("ErrorCondition"):
            raise PrimError("not_covered")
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
            row = {"at": at, "line": label, "destination": destination, "estimated": expected is not None, "line_ref": line_id.casefold()}
            ref = val(obj(j.get("FramedVehicleJourneyRef")).get("DatedVehicleJourneyRef"))
            key = (line_id, ref) if ref else (line_id, at, destination)
            if key not in out or (row["estimated"] and not out[key]["estimated"]):
                out[key] = row
    return sorted(out.values(), key=lambda row: row["at"])[:240]


def line_stops(data, now, line, direction=""):
    groups = {}
    for delivery in deliveries(data, "EstimatedTimetableDelivery"):
        for frame in seq(delivery.get("EstimatedJourneyVersionFrame")):
            for journey in seq(obj(frame).get("EstimatedVehicleJourney")):
                j = obj(journey)
                if (val(j.get("LineRef")).rstrip(":").casefold() != line.rstrip(":").casefold()
                        or str(j.get("Cancellation", "")).lower() == "true"):
                    continue
                calls = j.get("EstimatedCalls")
                if isinstance(calls, dict) and "EstimatedCall" in calls:
                    calls = calls["EstimatedCall"]
                for call in seq(calls):
                    c = obj(call)
                    ref = val(c.get("StopPointRef"))
                    if not ref or str(c.get("Cancellation", "")).lower() == "true":
                        continue
                    if val(c.get("DepartureBoardingActivity")).casefold() == "noboarding":
                        continue
                    rows = departures({"Siri": {"ServiceDelivery": {"StopMonitoringDelivery": {
                        "MonitoredStopVisit": {"MonitoredVehicleJourney": {**j, "MonitoredCall": c}}
                    }}}}, now, direction=direction)
                    if not rows:
                        continue
                    if ref not in groups and len(groups) >= 300:
                        continue
                    dest = groups.setdefault(ref, {"id": ref, "name": "", "departures": {}})
                    name = plain(c.get("StopPointName"), 90)
                    if name:
                        dest["name"] = name
                    row = rows[0]
                    row.pop("line_ref", None)
                    key = (row["at"], row["destination"])
                    if key not in dest["departures"] or row["estimated"]:
                        dest["departures"][key] = row
    result = []
    for stop in sorted(groups.values(), key=lambda stop: (fold(stop["name"] or stop["id"]), stop["id"])):
        rows = sorted(stop["departures"].values(), key=lambda row: row["at"])[:6]
        result.append({**stop, "departures": rows})
    return result


def line_status(traffic_status, traffic):
    if traffic_status != "ok":
        return "unknown"
    if any(fold(m["channel"]) == "perturbation" for m in traffic):
        return "disrupted"
    if any(fold(m["channel"]) != "commercial" for m in traffic):
        return "notices"
    return "clear"


def messages(data, now):
    result = {}
    for d in deliveries(data, "GeneralMessageDelivery"):
        for item in seq(d.get("InfoMessage", d.get("infoMessage")))[:100]:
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


SLOTS = [(str(i), f"idfm.slot{i}") for i in range(1, 4)]
SETTINGS = [field("key", "idfm.key", kind="secret", help="idfm.key_help"),
            field("alerts", "idfm.alerts", kind="bool", default=False),
            field("background", "idfm.background", kind="bool", default=False, help="idfm.background_help")]
for i in range(1, 4):
    SETTINGS += [
        field(f"name{i}", f"idfm.slot{i}", default="Châtelet" if i == 1 else "", help="idfm.name_help"),
        field(f"stop{i}", f"idfm.stop{i}", default="STIF:StopArea:SP:42587:" if i == 1 else "", help="idfm.stop_help"),
        field(f"line{i}", f"idfm.line{i}", default="", help="idfm.line_help"),
        field(f"direction{i}", f"idfm.direction{i}", default="", help="idfm.direction_help"),
        field(f"whole{i}", f"idfm.whole{i}", kind="bool", default=False, help="idfm.whole_help"),
    ]


class IDFM(Plugin):
    id = "idfm"
    name = "idfm.name"
    description = "idfm.description"
    icon = "clock"
    opt_in = True
    private_storage = True
    interval = 20
    always = True
    settings = SETTINGS
    credits = [("Île-de-France Mobilités · PRIM", "https://prim.iledefrance-mobilites.fr/")]
    kinds = (("departures", "clock", 6, 4), ("traffic", "bell", 6, 4),
             ("next", "clock", 4, 3), ("stops", "map-pin", 7, 5),
             ("status", "alert", 4, 3), ("line", "list", 8, 6))
    widgets = [
        dict(type=f"idfm.{k}", label=f"idfm.{k}", icon=icon, w=w, h=h,
             fields=[] if k == "stops" else [
                 field("slot", "idfm.favorite", kind="select", default="1", choices=SLOTS)])
        for k, icon, w, h in kinds
    ]
    presets = [preset(f"idfm.{k}", icon, f"idfm.{k}", w=w, h=h, slot="1") for k, icon, w, h in kinds]

    async def start(self):
        self._lock = asyncio.Lock()
        self._cache = {}
        self._gate = {}
        self._blocked = {}
        self._seen = {}
        self._line_parsed = {}
        self._snapshot = None

    async def configure(self):
        self._seen.clear()
        self.refresh()

    def status(self):
        return None if self.config.get("key") else self.t("idfm.missing_key")

    @action("refresh", "idfm.refresh", icon="clock")
    async def refresh_departures(self):
        self.refresh()

    async def _fetch(self, key, product, params, parser, now):
        cache_key = (product, tuple(sorted(params.items())))
        cached = self._cache.get(cache_key)
        digest = hashlib.sha256(key.encode()).digest()
        blocked = self._blocked.get((product, digest), (0, ""))
        if blocked[0] > now:
            return cached, blocked[1]
        mono = time.monotonic()
        gate = self._gate.get(cache_key)
        if gate and mono - gate[0] < INTERVAL:
            return cached, gate[1]
        self._gate[cache_key] = (mono, "offline")
        try:
            payload = await request(self.http, key, product, params)
            record = (now, parser(payload))
            self._cache[cache_key] = record
            self._gate[cache_key] = (mono, "")
            return record, ""
        except PrimError as e:
            self._gate[cache_key] = (mono, e.code)
            if e.backoff:
                self._blocked[(product, digest)] = (now + e.backoff, e.code)
            return cached, e.code

    async def poll(self):
        async with self._lock:
            cfg = dict(self.config)
            key = str(cfg.get("key") or "").strip()
            paused = cfg.get("background") is not True and not getattr(self.host, "clients", True)
            now = int(time.time())
            slots = {}
            for i in range(1, 4):
                stop, line, direction, name = (str(cfg.get(f"{k}{i}") or "").strip()
                                                for k in ("stop", "line", "direction", "name"))
                slot = {"name": name[:70], "departures": [], "traffic": [], "updated": None,
                        "traffic_updated": None, "status": "unconfigured", "traffic_status": "no_line",
                        "disrupted": False, "minutes": None, "seconds_remaining": None,
                        "departure_state": "unavailable", "due": False, "soon": False,
                        "departures_available": False, "traffic_available": False,
                        "estimated": None, "next_departure_at": None, "next_destination": None}
                slot.update(line_ref=line, identity=line_identity(line), line_updated=None, line_status="line_disabled", line_board=[],
                            service_status="unknown", direction=direction[:90])
                slots[str(i)] = slot
                if not stop and not line:
                    continue
                if (stop and not STOP.fullmatch(stop)) or (line and not LINE.fullmatch(line)) or len(direction) > 90:
                    slot.update(status="bad_ref", traffic_status="bad_ref", line_status="bad_ref")
                    continue
                if not key:
                    slot.update(status="missing_key", traffic_status="missing_key", line_status="missing_key")
                    continue
                if paused:
                    slot.update(status="paused", traffic_status="paused", line_status="paused")
                    continue
                if stop:
                    record, error = await self._fetch(key, "stop-monitoring", {"MonitoringRef": stop},
                        lambda data: departures(data, now), now)
                    slot["status"] = error or "empty"
                    if record:
                        slot["updated"], raw = record
                        healthy = not error and now - slot["updated"] <= 720
                        slot["departures_available"] = healthy
                        if healthy:
                            slot["departure_state"] = "empty"
                        filtered = [row for row in raw if (not line or row["line_ref"].rstrip(":") == line.rstrip(":").casefold())
                                    and (not direction or fold(direction) in fold(row["destination"]))
                                    and row["at"] >= now - 20]
                        slot["departures"] = [{**{k: v for k, v in row.items() if k != "line_ref"},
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
                if line:
                    record, error = await self._fetch(key, "general-message", {"LineRef": line},
                        lambda data: messages(data, now), now)
                    slot["traffic_status"] = error or "ok"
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
                            if cfg.get("alerts") and not first:
                                for ident in sorted(set(disruptive) - seen)[:3]:
                                    self.notify(self.t("idfm.traffic"), disruptive[ident]["text"], kind="attention")
                            if len(seen) > 256:
                                seen.clear()
                            seen.update(disruptive)
                    if cfg.get(f"whole{i}"):
                        params = {"LineRef": line}
                        record, error = await self._fetch(key, "requete-ligne", params,
                            lambda data: data, now)
                        slot["line_status"] = error or "empty"
                        if record:
                            slot["line_updated"], raw = record
                            cache_id = (line, direction)
                            cached = self._line_parsed.get(cache_id)
                            if cached is None or cached[0] != slot["line_updated"]:
                                try:
                                    cached = (slot["line_updated"], line_stops(raw, now, line, direction), "")
                                except PrimError as e:
                                    cached = (slot["line_updated"], [], e.code)
                                self._line_parsed[cache_id] = cached
                            slot["line_board"] = cached[1]
                            slot["line_status"] = error or cached[2] or ("ok" if cached[1] else "empty")
                elif cfg.get(f"whole{i}"):
                    slot["line_status"] = "no_line"
            active = {str(cfg.get(f"line{i}") or "").strip() for i in range(1, 4)}
            self._line_parsed = {k: v for k, v in self._line_parsed.items() if k[0] in active}
            payload = {"slots": slots}
            if payload != self._snapshot:
                self._snapshot = payload
                return payload
            return None
