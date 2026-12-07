import asyncio
import datetime
import sys
import types
from pathlib import Path
from unittest.mock import patch

core, ext = map(Path, sys.argv[1:3])
sys.path[:0] = [str(core.resolve() / "server"), str(ext.resolve()), str(ext.resolve() / "tests")]
from dashhub.automations import Automations
from test_idfm import Http, Integration, KEY, LINE, NOW, STOP, Response, alert, p, timetable, visit, wrap


async def check():
    traffic = wrap("GeneralMessageDelivery", "InfoMessage", [alert("test", "Fixture disruption")])
    plugin = await Integration().make(Http(Response(200, timetable(visit("La Défense", 183))),
                                           Response(200, traffic), Response(503), Response(503)),
                                      {"key": KEY, "stop1": STOP, "line1": LINE, "background": True})
    plugin.host.clients = set()

    async def action(actions):
        fired.extend(actions)
        return {"client": [], "errors": []}

    fired = []
    host = types.SimpleNamespace(state={}, run=action)
    engine = Automations(host)
    departure = {"id": "test-departure", "trigger": {"kind": "when", "conds": [
                 {"path": "idfm.slots.1.seconds_remaining", "op": "<=", "value": 180},
                 {"path": "idfm.slots.1.estimated", "op": "true"}]}, "actions": ["departure"]}
    disruption = {"id": "test-disruption", "trigger": {"kind": "when", "conds": [
                  {"path": "idfm.slots.1.disrupted", "op": "true"}]}, "actions": ["disruption"]}

    async def tick(offset, refresh=False):
        if refresh:
            plugin._gate.clear()
        with patch.object(p.time, "time", return_value=NOW + offset):
            state = await plugin.poll()
        if state is not None:
            host.state["idfm"] = state
        for auto in (departure, disruption):
            engine._check(auto, datetime.datetime.now(), False, offset)
        await asyncio.sleep(0)
        await asyncio.sleep(0)

    await tick(0)  # Both conditions begin false, or already true without triggering on startup.
    assert fired == []
    await tick(3)
    await tick(4)
    assert fired == ["departure"] and len(engine.history) == 1
    await tick(5, refresh=True)
    state = host.state["idfm"]["slots"]["1"]
    assert state["departure_state"] == "unavailable" and state["service_status"] == "unknown"
    assert fired == ["departure"]
    print("PASS: real DashHub automation engine fires once on threshold crossing, with no display; outage causes no trigger")


asyncio.run(check())
