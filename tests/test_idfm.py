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
    api.field = api.preset = lambda *a, **k: (a, k)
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


class Parsing(unittest.TestCase):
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
    def test_messages_expire_and_keep_text_not_markup(self):
        data=wrap("GeneralMessageDelivery","InfoMessage",
                  [alert("one","<p>Travaux &amp; retard</p>"), alert("old","Expiré",NOW-1)])
        self.assertEqual([x["text"] for x in p.messages(data,NOW)],["Travaux & retard"])
    def test_provider_failure_distinct_from_empty(self):
        data={"Siri":{"ServiceDelivery":{"StopMonitoringDelivery":[{"Status":"false"}]}}}
        with self.assertRaises(p.PrimError) as cx:
            p.departures(data,NOW)
        self.assertEqual(cx.exception.code,"not_covered")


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
            ext._gate.clear() # Advance the provider polling gate without a five-minute wait.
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
