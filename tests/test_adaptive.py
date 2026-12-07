import gzip
import hashlib
import json
import types
import unittest
from unittest.mock import patch

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer

from bulk_stream import journey_stream
from network_plan import GLOBAL, LINE as LINE_PRODUCT, SOFT_LIMIT, STOP as STOP_PRODUCT, plan_departures
from test_idfm import Http, KEY, LINE, NOW, Response, date, p, timetable, visit, wrap
import test_idfm as fixtures


def point(n):
    return f"STIF:StopPoint:Q:{n}:"


def route(n):
    return f"STIF:Line::C{n:05}:"


def journey(line, stops, name="La Défense", offset=0):
    return {"LineRef": {"value": line}, "DestinationName": [{"value": name}],
            "EstimatedCalls": {"EstimatedCall": [{"StopPointRef": {"value": stop},
                             "ExpectedDepartureTime": date(NOW + offset + 60 + i * 120)} for i, stop in enumerate(stops)]}}


def etd(*journeys):
    return wrap("EstimatedTimetableDelivery", "EstimatedJourneyVersionFrame",
                [{"EstimatedVehicleJourney": list(journeys)}])


def widget(n, stop, lines=(), which="next"):
    return {"id": str(n), "type": "idfm." + which, "stop": stop, "lines": [{"value": line} for line in lines]}


class Stream(unittest.IsolatedAsyncioTestCase):
    async def read(self, data, chunk=11):
        async def chunks():
            for n in range(0, len(data), chunk):
                yield data[n:n + chunk]
        return [v async for v in journey_stream(chunks())]

    async def test_split_utf8_and_multiple_nested_trips(self):
        rows = [journey(LINE, [point(i)], name="La Défense") for i in range(3)]
        data = json.dumps(etd(*rows), ensure_ascii=False).encode()
        self.assertEqual(await self.read(data, chunk=1), rows)

    async def test_malformed_and_trailing_delivery_error_are_not_published(self):
        good = json.dumps(etd(journey(LINE, [point(1)]))).encode()
        for bad in (good[:-2], good + b"{}",
                    good.replace(b'"Status": "true", ', b'').replace(
                        b'"EstimatedJourneyVersionFrame"', b'"Status": false, "EstimatedJourneyVersionFrame"'),
                    b'{"Siri":{"ServiceDelivery":{"Other":[]}}}'):
            with self.assertRaises(ValueError):
                await self.read(bad)

    async def test_decompressed_limit(self):
        data = json.dumps(etd(journey(LINE, [point(1)]))).encode()
        with patch("bulk_stream.MAX_BODY", 15):
            with self.assertRaises(ValueError):
                await self.read(data)


class Planner(unittest.TestCase):
    def specs(self, pairs):
        return [("", stop, (line,) if line else (), "", False, False) for stop, line in pairs]

    def test_threshold_uses_unique_sources_by_product(self):
        four = self.specs([(point(i), LINE) for i in range(4)])
        plan = plan_departures(four * 10, lambda _: ())
        self.assertFalse(plan.global_active)
        self.assertEqual(plan.forecast, {STOP_PRODUCT: 0, LINE_PRODUCT: 288})
        self.assertTrue(all(source == (LINE_PRODUCT, (LINE,)) for source in plan.stop_source.values()))
        six = self.specs([(point(i), route(i)) for i in range(1, 7)])
        plan = plan_departures(six, lambda _: ())
        self.assertTrue(plan.global_active)
        self.assertEqual(plan.forecast, {STOP_PRODUCT: 1728, LINE_PRODUCT: 0, GLOBAL: 720})
        self.assertTrue(all(source[0] == GLOBAL for source in plan.stop_source.values()))
        self.assertFalse(plan_departures(six[:3], lambda _: ()).global_active)

    def test_same_stop_different_lines_does_not_count_twice(self):
        plan = plan_departures(self.specs([(point(1), route(i)) for i in range(9)]), lambda _: ())
        self.assertEqual(plan.forecast[STOP_PRODUCT], 288)
        self.assertFalse(plan.global_active)


class Network(unittest.IsolatedAsyncioTestCase):
    async def plugin(self, http, widgets, **settings):
        ext = await fixtures.Integration().make(http, {"key": KEY, **settings})
        ext.host.deck = {"pages": [{"widgets": widgets}]}
        return ext

    async def poll(self, ext, offset=0):
        with patch.object(p.time, "time", return_value=NOW + offset), patch.object(p, "monotonic", return_value=1000 + offset):
            return await ext.poll()

    async def test_four_quays_same_line_one_get(self):
        refs = [point(i) for i in range(1, 5)]
        http = Http(Response(200, etd(journey(LINE, refs))))
        ext = await self.plugin(http, [widget(i, ref, (LINE,)) for i, ref in enumerate(refs)])
        state = await self.poll(ext)
        self.assertEqual([(c[0].rsplit("/", 1)[-1], c[1]["params"]) for c in http.calls],
                         [(LINE_PRODUCT, {"LineRef": LINE})])
        self.assertEqual([state["widgets"][str(i)]["items"][0]["minutes"] for i in range(4)], [1, 3, 5, 7])
        await self.poll(ext, 10)
        self.assertEqual(len(http.calls), 1)

    async def test_line_board_already_loaded_is_reused_for_a_stop(self):
        r = point(13)
        http = Http(Response(200, etd(journey(LINE, [r]))))
        ext = await self.plugin(http, [widget(1, r, (LINE,)), widget(2, "", (LINE,), "line")])
        state = await self.poll(ext)
        self.assertEqual(len(http.calls), 1)
        self.assertEqual(state["widgets"]["1"]["items"][0]["minutes"], 1)
        self.assertEqual(state["widgets"]["2"]["items"][0]["line_status"], "ok")

    async def test_missing_quay_falls_back_to_that_quay_only(self):
        refs = [point(i) for i in range(1, 5)]
        http = Http(Response(200, etd(journey(LINE, refs[:-1]))),
                    Response(200, timetable(visit("La Défense", 60))))
        ext = await self.plugin(http, [widget(i, ref, (LINE,)) for i, ref in enumerate(refs)])
        state = await self.poll(ext)
        self.assertEqual(len(http.calls), 2)
        self.assertEqual(http.calls[1][1]["params"], {"MonitoringRef": refs[-1]})
        self.assertTrue(all(w["items"][0]["departures_available"] for w in state["widgets"].values()))

    async def test_global_uses_one_request_for_six_lines_and_no_alerts(self):
        pairs = [(point(i), route(i)) for i in range(1, 7)]
        sample = etd(*(journey(line, [ref]) for ref, line in pairs), journey(route(10), [point(1)]))
        http = Http(Response(200, sample), Response(200, etd(
            *(journey(line, [ref], offset=120) for ref, line in pairs))))
        ext = await self.plugin(http, [widget(i, ref, (line,)) for i, (ref, line) in enumerate(pairs)])
        state = await self.poll(ext)
        self.assertEqual([c[1]["params"] for c in http.calls], [{"LineRef": "ALL"}])
        self.assertEqual(ext._network_plan[GLOBAL], 720)
        self.assertTrue(all(w["items"][0]["minutes"] == 1 for w in state["widgets"].values()))
        self.assertEqual(ext.notifications, [])
        await self.poll(ext, 119)
        self.assertEqual(len(http.calls), 1)
        await self.poll(ext, 120)
        self.assertEqual(len(http.calls), 2)
        self.assertNotIn(route(10), next(iter(ext._cache.values()))[1].lines)

    async def test_real_http_gzip_is_streamed_and_checked(self):
        stop = point(101)
        body = gzip.compress(json.dumps(etd(journey(LINE, [stop])), ensure_ascii=False).encode())
        captures = []
        async def handler(req):
            captures.append((req.query.get("LineRef"), req.headers.get("Accept-Encoding")))
            response = web.StreamResponse(headers={"Content-Encoding": "gzip", "Content-Type": "application/json"})
            await response.prepare(req)
            for i in range(0, len(body), 13):
                await response.write(body[i:i + 13])
            await response.write_eof()
            return response
        app = web.Application()
        app.router.add_get("/" + GLOBAL, handler)
        async with TestServer(app) as server, aiohttp.ClientSession() as http:
            with patch.object(p, "ROOT", str(server.make_url("/")).rstrip("/")):
                projection = await p.request_projection(http, KEY, p.DeparturesProjection(NOW, {LINE: {stop}}, set()))
        self.assertEqual(captures, [("ALL", "gzip")])
        self.assertEqual(projection.stop(stop, {LINE: ()})[0]["destination"], "La Défense")

    async def test_unfiltered_global_requires_every_catalogued_line(self):
        refs = [point(i) for i in range(1, 5)]
        sample = etd(*(journey(LINE, [ref]) for ref in refs), journey(route(26), refs[1:]))
        http = Http(Response(200, sample), Response(200, timetable(visit("Fallback", 120))))
        ext = await self.plugin(http, [widget(i, ref) for i, ref in enumerate(refs)])
        ext._coverage_cache = frozenset(refs), {ref: {LINE: {ref}, route(26): {ref}} for ref in refs}
        state = await self.poll(ext)
        self.assertEqual([c[1]["params"] for c in http.calls], [{"LineRef": "ALL"}, {"MonitoringRef": refs[0]}])
        self.assertEqual(state["widgets"]["0"]["items"][0]["next_destination"], "Fallback")

    async def test_global_quota_does_not_spray_targeted_calls(self):
        http = Http(Response(429, headers={"Retry-After": "1200"}))
        ext = await self.plugin(http, [widget(i, point(i), (route(i),)) for i in range(1, 7)])
        state = await self.poll(ext)
        self.assertTrue(all(w["items"][0]["status"] == "quota" for w in state["widgets"].values()))
        await self.poll(ext, 180)
        self.assertEqual(len(http.calls), 1)

    async def test_rolling_limit_applies_per_product_and_key(self):
        http = Http()
        ext = await self.plugin(http, [widget(1, point(1), (LINE,))])
        digest = hashlib.sha256(KEY.encode()).digest()
        ext._daily[(STOP_PRODUCT, digest)].extend([999] * SOFT_LIMIT)
        await self.poll(ext)
        self.assertFalse(http.calls)

    async def test_zone_rollup_requires_all_known_matching_quays(self):
        q1, q2, q3 = [point(x) for x in (100, 101, 102)]
        area = "STIF:StopArea:SP:800:"
        projection = p.DeparturesProjection(NOW, {LINE: {area, q1, q2}}, set())
        projection.visit(journey(LINE, [q1, q2]))
        self.assertEqual([x["at"] for x in projection.stop(area, {LINE: {q1, q2}})], [NOW + 60, NOW + 180])
        self.assertIsNone(projection.stop(area, {LINE: {q1, q3}}))
        self.assertIsNone(projection.stop(q3, {LINE: ()}))
