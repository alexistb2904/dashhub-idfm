import asyncio
import json
import sys
import time
import types
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

try:
    import dashhub.api
except ModuleNotFoundError:
    pkg = types.ModuleType("dashhub")
    api = types.ModuleType("dashhub.api")
    api.Plugin = object
    api.action = lambda *a, **k: lambda f: f
    api.field = lambda *a, **k: (a, k)
    api.preset = lambda label, icon, kind, **props: {"widget": {"type": kind, **props}}
    pkg.api = api
    sys.modules["dashhub"] = pkg
    sys.modules["dashhub.api"] = api

import plugin as p

NOW = 1_800_000_000
STOP = "STIF:StopArea:SP:42587:"
LINE = "STIF:Line::C01371:"
KEY = "synthetic-token-never-publish"


def date(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


def visit(dest, offset, estimated=True, status="onTime", line=LINE):
    mode = "ExpectedDepartureTime" if estimated else "AimedDepartureTime"
    return {"MonitoredVehicleJourney": {"LineRef": {"value": line},
             "PublishedLineName": [{"value": "1"}], "DestinationName": [{"value": dest}],
             "MonitoredCall": {mode: date(NOW + offset), "DepartureStatus": status}}}


def wrap(family, key, values):
    return {"Siri":{"ServiceDelivery":{family:[{"Status":"true",key:values}]}}}


def timetable(*visits):
    return wrap("StopMonitoringDelivery", "MonitoredStopVisit", list(visits))


def alert(ref, msg, end=NOW+600):
    return {"InfoMessageIdentifier":{"value":ref},"InfoChannelRef":{"value":"Perturbation"},
            "ValidUntilTime":date(end),"Content":{"Message":[{"MessageText":msg}]}}


def route_timetable():
    j = {"LineRef": {"value": LINE}, "DestinationName": [{"value": "La Défense"}],
         "EstimatedCalls": {"EstimatedCall": [
             {"StopPointName": [{"value": "Châtelet"}], "StopPointRef": {"value": "STIF:StopPoint:Q:1:"},
              "ExpectedDepartureTime": date(NOW + 60)},
             {"StopPointName": [{"value": "Concorde"}], "StopPointRef": {"value": "STIF:StopPoint:Q:2:"},
              "AimedDepartureTime": date(NOW + 120)},
             {"StopPointName": [{"value": "Not served"}], "StopPointRef": {"value": "STIF:StopPoint:Q:3:"},
              "Cancellation": True, "ExpectedDepartureTime": date(NOW + 180)}]}}
    return wrap("EstimatedTimetableDelivery", "EstimatedJourneyVersionFrame",
                [{"EstimatedVehicleJourney": [j, {**j, "LineRef": {"value": "STIF:Line::C01234:"}}]}])


class Parsing(unittest.TestCase):
    def test_line_identities_follow_provider_ids_not_names(self):
        self.assertEqual(p.line_identity(LINE), ["1", "metro", "ffbe00", "000000"])
        self.assertEqual(p.line_identity("line:IDFM:c01742")[:3], ["A", "rer", "ff1400"])
        self.assertEqual(p.line_identity("IDFM:C01736")[:3], ["N", "train", "00a092"])
        self.assertIsNone(p.line_identity("1"))
        self.assertIsNone(p.line_identity("STIF:Line::C999999:"))
        self.assertGreater(len(p.line_catalog()), 2000)

    def test_departures_select_and_sort(self):
        data = timetable(visit("Château de Vincennes",120), visit("La Défense",180),
                         visit("La Défense",60,False), visit("La Défense",5,status="cancelled"),
                         visit("La Défense",360,line="STIF:Line::C12345:"), visit("La Défense",-80))
        result=p.departures(data,NOW,line=LINE,direction="defense")
        self.assertEqual([(x["at"]-NOW,x["estimated"]) for x in result],[(60,False),(180,True)])
    def test_duplicates(self):
        x=visit("La Défense",100)
        self.assertEqual(len(p.departures(timetable(x,x),NOW)),1)
    def test_invalid_is_not_an_empty_timetable(self):
        with self.assertRaises(p.PrimError):
            p.departures({},NOW)
        self.assertEqual(p.departures(timetable(),NOW),[])
    def test_plain_decodes_once_and_handles_quoted_tag_attributes(self):
        self.assertEqual(p.plain('<p title="1 > 0">Travaux &amp; retard</p><!-- note -->'), "Travaux & retard")
        self.assertEqual(p.plain("A &lt; B &amp;lt; C"), "A < B &lt; C")

    def test_messages_expire_and_keep_text_not_markup(self):
        data=wrap("GeneralMessageDelivery","InfoMessage",
                  [alert("one","<p>Travaux &amp; retard</p>"), alert("old","Expiré",NOW-1)])
        self.assertEqual([x["text"] for x in p.messages(data,NOW)],["Travaux & retard"])
    def test_provider_failure_distinct_from_empty(self):
        data={"Siri":{"ServiceDelivery":{"StopMonitoringDelivery":[{"Status":"false"}]}}}
        with self.assertRaises(p.PrimError) as cx:
            p.departures(data,NOW)
        self.assertEqual(cx.exception.code,"invalid")

    def test_whole_line_groups_only_valid_departures(self):
        rows = p.line_stops(route_timetable(), NOW, LINE, "la defense")
        self.assertEqual([x["name"] for x in rows], ["Châtelet", "Concorde"])
        self.assertTrue(rows[0]["departures"][0]["estimated"])
        self.assertFalse(rows[1]["departures"][0]["estimated"])
        self.assertEqual(p.line_stops(route_timetable(), NOW, LINE, "vincennes"), [])

    def test_status_does_not_infer_clear_from_errors(self):
        self.assertEqual(p.line_status("offline", []), "unknown")
        self.assertEqual(p.line_status("ok", [{"channel": "Commercial"}]), "clear")
        self.assertEqual(p.line_status("ok", [{"channel": "Information"}]), "notices")
        self.assertEqual(p.line_status("ok", [{"channel": "Perturbation"}]), "disrupted")


class Response:
    def __init__(self,status,body=None,headers=None):
        self.status=status
        self.body=body
        self.headers=headers or {}
        self.content=self
    async def __aenter__(self): return self
    async def __aexit__(self,*args): return False
    async def iter_chunked(self,n):
        data=json.dumps(self.body).encode()
        for i in range(0,len(data),n):
            yield data[i:i+n]


class Http:
    def __init__(self,*responses):
        self.responses=list(responses)
        self.calls=[]
    def get(self,url,**kw):
        self.calls.append((url,kw))
        return self.responses.pop(0)


class Integration(unittest.IsolatedAsyncioTestCase):
    async def make(self,http,config):
        ext=object.__new__(p.IDFM)
        ext.host=types.SimpleNamespace(http=http)
        if p.Plugin is object:
            ext.http=http
        ext.config=config
        ext.t=lambda key: key
        ext.notifications=[]
        ext.notify=lambda *a,**k: ext.notifications.append(a)
        await ext.start()
        return ext

    async def test_widget_pickers_search_offline_catalogues(self):
        ext = await self.make(Http(), {})
        routes = json.loads((await ext.lines(None)).text)
        self.assertGreater(len(routes), 2000)
        self.assertTrue(any(x["label"] == "Métro 14" for x in routes))
        found = json.loads((await ext.stops(types.SimpleNamespace(query={"q": "Chatelet"}))).text)
        self.assertTrue(any("Châtelet" in x["label"] and p.STOP.fullmatch(x["value"]) for x in found))
        chosen = found[0]["value"]
        kept = json.loads((await ext.stops(types.SimpleNamespace(query={"q": "", "keep": chosen}))).text)
        self.assertEqual([x["value"] for x in kept], ["", chosen])
        self.assertEqual(ext.http.calls, [])

    async def test_catalogues_leave_memory_once_the_pickers_rest(self):
        ext = await self.make(Http(), {})
        widget = {"id": "sample", "type": "idfm.next", "route": "STIF:Line::C01199:", "stop": "STIF:StopPoint:Q:420561:"}
        ext.host.deck = {"pages": [{"widgets": [widget]}]}
        held = lambda: [name for name in p.CATALOGUES if name in ext.__dict__] + ["lines"] * p.line_catalog.cache_info().currsize
        picker = types.SimpleNamespace(query={"route": widget["route"]})
        before = (await ext.stops(picker)).text
        with patch.object(p, "monotonic", return_value=ext._picked + p.PICKER_KEEP - 1):
            first = await ext.poll()
            self.assertIn("stop_index", held())
        with patch.object(p, "monotonic", return_value=ext._picked + p.PICKER_KEEP):
            await ext.poll()
            self.assertEqual(held(), [])
            with patch.object(p, "widget_specs", side_effect=AssertionError("the same widgets were planned again")):
                await ext.poll()
            widget["stop"] = "STIF:StopPoint:Q:420562:"
            second = await ext.poll()
            self.assertNotEqual(first["widgets"]["sample"]["targets"], second["widgets"]["sample"]["targets"])
            self.assertEqual(held(), [])
        self.assertEqual((await ext.stops(picker)).text, before)

    async def test_bus_178_uses_the_platform_for_the_selected_terminus(self):
        route = "STIF:Line::C01199:"
        direction = "C01199|La Défense"
        right = "STIF:StopPoint:Q:420561:"
        wrong = "STIF:StopPoint:Q:420562:"
        http = Http(Response(200, timetable(visit("La Défense (voie Perronet Nord)", 180, line=route),
                                           visit("Gare de Gennevilliers RER", 100, line=route))))
        ext = await self.make(http, {"key": KEY})
        options = json.loads((await ext.directions(types.SimpleNamespace(query={"route": route}))).text)
        self.assertIn("La Défense", {o["label"] for o in options})
        filtered = json.loads((await ext.stops(types.SimpleNamespace(query={"route": route, "towards": direction}))).text)
        found = [o for o in filtered if "Deslandes - Caboeufs" in o["label"]]
        self.assertEqual([(o["value"], o["hint"]) for o in found], [(right, "La Défense")])
        self.assertNotIn(wrong, [o["value"] for o in filtered])
        widget = {"id": "sample", "type": "idfm.next", "route": route, "towards": direction, "stop": wrong}
        ext.host.deck = {"pages": [{"widgets": [widget]}]}
        with patch.object(p.time, "time", return_value=NOW):
            self.assertEqual((await ext.poll())["widgets"]["sample"]["targets"], [])
            self.assertFalse(http.calls)
            widget["stop"] = right
            out = await ext.poll()
        self.assertEqual(http.calls[0][1]["params"], {"MonitoringRef": right})
        self.assertEqual(out["widgets"]["sample"]["items"][0]["next_destination"], "La Défense (voie Perronet Nord)")
        self.assertTrue(p.direction_matches("Gare de Gennevilliers - RER", (), {"destination": "Gennevilliers RER"}))
        self.assertTrue(p.direction_matches("La Défense", ("23722",), {"destination_ref": "STIF:StopPoint:Q:23722:"}))

    async def test_clear_disrupted_uncovered_and_no_data_are_separate(self):
        refs = [f"STIF:Line::C{i:05}:" for i in range(1, 5)]
        true_feed = lambda rows: wrap("GeneralMessageDelivery", "InfoMessage", rows)
        def unavailable(reason):
            return {"Siri": {"ServiceDelivery": {"GeneralMessageDelivery": [
                {"Status": False, "ErrorCondition": {reason: {"Description": "Fixture"}}}]}}}
        http = Http(Response(200, true_feed([])), Response(200, true_feed([alert("x", "Work")])),
                    Response(200, unavailable("InvalidDataReferencesError")),
                    Response(200, unavailable("NoInfoForTopicError")))
        ext = await self.make(http, {"key": KEY})
        ext.host.deck = {"pages": [{"widgets": [{"id": "status", "type": "idfm.status",
                                                 "lines": [{"value": ref} for ref in refs]}]}]}
        with patch.object(p.time, "time", return_value=NOW):
            items = (await ext.poll())["widgets"]["status"]["items"]
        self.assertEqual([item["service_status"] for item in items], ["clear", "disrupted", "not_covered", "no_data"])
        self.assertEqual([item["traffic_available"] for item in items], [True, True, False, False])
        self.assertEqual([item["disrupted"] for item in items], [False, True, False, False])
        with self.assertRaises(p.PrimError) as cx:
            p.messages({"Siri": {"ServiceDelivery": {"GeneralMessageDelivery": [{"Status": True}]}}}, NOW)
        self.assertEqual(cx.exception.code, "no_data")

    async def test_shared_sources_across_new_widgets(self):
        second = "STIF:Line::C01742:"
        data = timetable(visit("La Défense", 120), visit("Cergy", 180, line=second))
        http = Http(Response(200, data), Response(200, wrap("GeneralMessageDelivery", "InfoMessage", [])),
                    Response(200, wrap("GeneralMessageDelivery", "InfoMessage", [alert("a", "Works")])))
        ext = await self.make(http, {"key": KEY})
        ext.host.deck = {"pages": [{"widgets": [
            {"id": "next", "type": "idfm.next", "stop": STOP, "lines": [{"value": LINE}]},
            {"id": "board", "type": "idfm.departures", "stop": STOP, "lines": [{"value": second}]},
            {"id": "status", "type": "idfm.status", "lines": [{"value": LINE}, {"value": second}]},
            {"id": "traffic", "type": "idfm.traffic", "lines": [{"value": second}]}
        ]}]}
        with patch.object(p.time, "time", return_value=NOW):
            out = await ext.poll()
            await ext.poll()
        self.assertEqual(len(http.calls), 3)
        w = out["widgets"]
        self.assertEqual(w["next"]["items"][0]["next_destination"], "La Défense")
        self.assertEqual(w["board"]["items"][0]["next_destination"], "Cergy")
        self.assertEqual([v["service_status"] for v in w["status"]["items"]], ["clear", "disrupted"])
        self.assertEqual(w["status"]["targets"][1], w["traffic"]["targets"][0])

    async def test_large_selection_remains_configured_and_fetches_fairly(self):
        ext = await self.make(Http(*(Response(200, wrap("GeneralMessageDelivery", "InfoMessage", []))
                                     for _ in range(12))), {"key": KEY})
        refs = [{"value": f"STIF:Line::C{i:05}:"} for i in range(12)]
        ext.host.deck = {"pages": [{"widgets": [{"id": "lines", "type": "idfm.status", "lines": refs}]}]}
        for step in (0, 20, 40):
            with patch.object(p.time, "time", return_value=NOW + step), patch.object(p, "monotonic", return_value=1000+step):
                out = await ext.poll()
        self.assertEqual(len(out["widgets"]["lines"]["items"]), 12)
        self.assertEqual(len(ext.http.calls), 12)
        self.assertTrue(all(x["traffic_available"] for x in out["widgets"]["lines"]["items"]))

    async def test_fresh_widgets_and_blank_legacy_slots_do_not_fetch(self):
        ext = await self.make(Http(), {"key": KEY, "background": True})
        ext.host.clients = set()
        ext.host.deck = {"pages": [{"widgets": [
            {"id": kind, "type": "idfm." + kind, "stop": "", "stops": [], "lines": []}
            for kind in p.FIELDS
        ] + [{"id": "legacy", "type": "idfm.next", "slot": "1"}]}]}
        state = await ext.poll()
        self.assertEqual(len(state["widgets"]), len(p.FIELDS))
        self.assertTrue(all(not w["targets"] for w in state["widgets"].values()))
        self.assertEqual(state["targets"], {})
        self.assertEqual(state["slots"]["1"]["status"], "unconfigured")
        self.assertEqual(state["slots"]["1"]["name"], "")
        self.assertEqual(ext.http.calls, [])
        self.assertTrue(all(not {"stop", "stops", "lines", "slot"} & preset["widget"].keys()
                            for preset in ext.presets))

    async def test_no_key_or_bad_stop_never_fetches(self):
        http=Http()
        ext=await self.make(http,{"stop1":STOP,"stop2":"https://example.com"})
        state=await ext.poll()
        self.assertEqual(state["slots"]["1"]["status"],"missing_key")
        self.assertEqual(state["slots"]["2"]["status"],"bad_ref")
        self.assertFalse(http.calls)

    async def test_cache_shared_across_favorites_and_concurrent_polls(self):
        data=timetable(visit("La Défense",120),visit("Château de Vincennes",180))
        http=Http(Response(200,data),Response(200,wrap("GeneralMessageDelivery","InfoMessage",[])))
        ext=await self.make(http,{"key":KEY,"stop1":STOP,"line1":LINE,"direction1":"la defense","stop2":STOP})
        with patch.object(p.time, "time", return_value=NOW):
            answers=await asyncio.gather(ext.poll(),ext.poll())
        state=next(x for x in answers if x)
        self.assertEqual(len(http.calls),2)
        self.assertEqual(state["slots"]["1"]["minutes"],2)
        self.assertEqual(len(state["slots"]["2"]["departures"]),2)
        self.assertNotIn(KEY,json.dumps(state))
        for url, kw in http.calls:
            self.assertTrue(url.startswith(p.ROOT+"/"))
            self.assertEqual(kw["headers"]["apikey"],KEY)
            self.assertFalse(kw["allow_redirects"])

    async def test_quota_and_retry_after(self):
        http=Http(Response(429,headers={"Retry-After":"1200"}))
        ext=await self.make(http,{"key":KEY,"stop1":STOP,"stop2":"STIF:StopArea:SP:123:"})
        with patch.object(p.time,"time",return_value=NOW):
            state=await ext.poll()
        self.assertEqual(len(http.calls),1)
        self.assertEqual(state["slots"]["2"]["status"],"quota")

    async def test_new_alert_notifies_once_and_does_not_notify_at_start(self):
        feed=lambda *m: wrap("GeneralMessageDelivery","InfoMessage",list(m))
        ext=await self.make(Http(Response(200,timetable()),Response(200,feed(alert("a","A"))),
                           Response(200,timetable()),Response(200,feed(alert("a","A"),alert("b","B")))),
                           {"key":KEY,"stop1":STOP,"line1":LINE,"stop2":STOP,"line2":LINE,"alerts":True})
        with patch.object(p.time,"time",return_value=NOW):
            await ext.poll()
            self.assertEqual(ext.notifications,[])
            ext._gate.clear()
            state=await ext.poll()
            await ext.poll()
        self.assertTrue(state["slots"]["1"]["disrupted"])
        self.assertEqual(ext.notifications,[("idfm.traffic","B")])

    async def test_temporary_error_keeps_stale_values_but_not_automation_minutes(self):
        ext=await self.make(Http(Response(200,timetable(visit("La Défense",480))),Response(503)),
                           {"key":KEY,"stop1":STOP})
        with patch.object(p.time,"time",return_value=NOW):
            await ext.poll()
        ext._gate.clear()
        with patch.object(p.time,"time",return_value=NOW+300):
            state=await ext.poll()
        self.assertIsNone(state["slots"]["1"]["minutes"])
        self.assertEqual(state["slots"]["1"]["status"],"offline")
        self.assertTrue(state["slots"]["1"]["departures"])

    async def test_countdown_states_and_automation_fields(self):
        ext = await self.make(Http(Response(200, timetable(visit("La Défense", 181))),
                                   Response(200, wrap("GeneralMessageDelivery", "InfoMessage", []))),
                              {"key": KEY, "stop1": STOP, "line1": LINE})
        for passed, bucket, seconds in [(0, "later", 181), (1, "soon", 180), (150, "soon", 31),
                                        (151, "due", 30), (181, "due", 0), (202, "empty", None)]:
            with patch.object(p.time, "time", return_value=NOW + passed):
                slot = (await ext.poll())["slots"]["1"]
            self.assertEqual((slot["departure_state"], slot["seconds_remaining"]), (bucket, seconds))
            self.assertEqual(slot["soon"], bucket == "soon")
            self.assertEqual(slot["due"], bucket == "due")
            self.assertEqual(slot["estimated"], True if seconds is not None else None)
            self.assertTrue(slot["departures_available"])
            self.assertTrue(slot["traffic_available"])
            self.assertEqual(slot["service_status"], "clear")
            self.assertEqual(slot["next_destination"], "La Défense" if seconds is not None else None)
        self.assertEqual(len(ext.http.calls), 2)

    async def test_disconnected_retires_state_unless_background_enabled(self):
        http = Http(Response(200, timetable(visit("La Défense", 20, estimated=False))))
        ext = await self.make(http, {"key": KEY, "stop1": STOP})
        ext.host.clients = set()
        with patch.object(p.time, "time", return_value=NOW):
            off = (await ext.poll())["slots"]["1"]
            self.assertEqual(off["status"], "paused")
            self.assertEqual(http.calls, [])
            ext.config["background"] = True
            active = (await ext.poll())["slots"]["1"]
            self.assertTrue(active["due"])
            self.assertFalse(active["estimated"])
            ext.config["background"] = False
            stale = (await ext.poll())["slots"]["1"]
            self.assertFalse(stale["due"])
            self.assertIsNone(stale["seconds_remaining"])
            self.assertFalse(stale["departures_available"])
        self.assertEqual(len(http.calls), 1)

    async def test_whole_line_opt_in_shared_and_no_stop_required(self):
        http = Http(Response(200, wrap("GeneralMessageDelivery", "InfoMessage", [])),
                    Response(200, route_timetable()))
        ext = await self.make(http, {"key":KEY, "line1":LINE, "whole1":True,
                                   "line2":LINE, "whole2":True, "direction2":"vincennes",
                                   "line3":LINE})
        with patch.object(p.time, "time", return_value=NOW):
            state = await ext.poll()
            await ext.poll()
        self.assertEqual([x[0].rsplit("/", 1)[-1] for x in http.calls], ["general-message", "requete-ligne"])
        self.assertEqual(http.calls[1][1]["params"], {"LineRef":LINE})
        self.assertEqual(len(state["slots"]["1"]["line_board"]), 2)
        self.assertEqual(state["slots"]["2"]["line_status"], "empty")
        self.assertEqual(state["slots"]["3"]["line_status"], "line_disabled")
        self.assertEqual(state["slots"]["1"]["service_status"], "clear")
