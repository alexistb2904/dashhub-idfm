"""Generate README screenshots from the actual DashHub dashboard on isolated data.
Only the PRIM responses are synthetic. No external API or real key is used.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

CORE, EXT, OUT = map(lambda x: Path(x).resolve(), sys.argv[1:4])
OUT.mkdir(parents=True, exist_ok=True)
code = '''
from datetime import datetime, timezone
import time
from dashhub.host import Host
from dashhub import web
discover = Host.discover

def stamp(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()

async def fake(http, key, product, params):
    assert key == "fixture-only"
    now = time.time()
    if product == "general-message":
        items = [{"InfoMessageIdentifier":{"value":"fixture-travaux"}, "InfoChannelRef":{"value":"Perturbation"},
                  "ValidUntilTime":stamp(now+3600),
                  "Content":{"Message":[{"MessageText":"Planned works from 22:30. No service between Châtelet and Gare de Lyon."}]}}]
        kind, field = "GeneralMessageDelivery", "InfoMessage"
    else:
        items = [{"MonitoredVehicleJourney":{"LineRef":{"value":"STIF:Line::C01371:"},
                  "PublishedLineName":[{"value":"M1"}], "DestinationName":[{"value":"La Défense"}],
                  "MonitoredCall":{("ExpectedDepartureTime" if i < 2 else "AimedDepartureTime"):stamp(now+delay)}}}
                  for i,delay in enumerate((105,345,575))]
        kind, field = "StopMonitoringDelivery", "MonitoredStopVisit"
    return {"Siri":{"ServiceDelivery":{kind:[{"Status":True,field:items}]}}}

def with_fixture(self):
    discover(self)
    plugin = self.plugins["idfm"]
    sys.modules[plugin.__class__.__module__].request = fake

import sys
Host.discover = with_fixture
web.serve()
'''
with tempfile.TemporaryDirectory(prefix="idfm-capture-") as data:
    root = Path(data)
    folder = root / "extensions/idfm"
    folder.mkdir(parents=True)
    (root / "plugins").mkdir()
    for name in ("plugin.py","dashhub.json","widget.js","widget.css"):
        shutil.copyfile(EXT / name, folder / name)
    shutil.copytree(EXT / "locales", folder / "locales")
    (root / "plugins/idfm.json").write_text(json.dumps({"key":"fixture-only","line1":"STIF:Line::C01371:","direction1":"la defense"}))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port=sock.getsockname()[1]
    (root / "settings.json").write_text(json.dumps({"onboarded":True,"pc_ip":"127.0.0.1","port":port,"opted":["idfm"],"language":"en",
        "disabled":[p.name for p in (CORE/"plugins").iterdir()]}))
    widgets = [dict(id="departures",type="idfm.departures",x=0,y=0,w=12,h=5,slot="1"),
               dict(id="traffic",type="idfm.traffic",x=12,y=0,w=8,h=5,slot="1")]
    (root / "deck.json").write_text(json.dumps({"pages":[dict(id="demo",name="Trajet",icon="clock",cols=10,rows=5,widgets=widgets)],
                   "theme":{"accent":"#913744"},"idle":{"seconds":0,"level":1}}))
    with open(root/"output.log","w+") as log:
        proc=subprocess.Popen([sys.executable,"-c",code],cwd=CORE,stdout=log,stderr=log,
                              env={**os.environ,"PYTHONPATH":str(CORE/"server"),"DASHHUB_DATA":str(root)})
        base=f"http://127.0.0.1:{port}"
        try:
            for _ in range(120):
                try:
                    with socket.create_connection(("127.0.0.1",port),.15): break
                except OSError:
                    if proc.poll() is not None: raise RuntimeError("DashHub exited")
                    time.sleep(.15)
            else: raise RuntimeError("DashHub did not start")
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_BIN"),args=["--no-sandbox"])
                p=browser.new_page(viewport={"width":1024,"height":600},locale="en-GB",device_scale_factor=1)
                errors=[]
                p.on("pageerror",lambda e: errors.append(str(e)))
                p.goto(base+"/")
                expect(p.get_by_text("La Défense",exact=False).first).to_be_visible(timeout=22000)
                expect(p.get_by_text("Planned works",exact=False)).to_be_visible(timeout=10000)
                expect(p.locator(".dh-idfm-rows").first.locator("li")).to_have_count(3)
                expect(p.get_by_text("Scheduled",exact=True)).to_be_visible()
                expect(p.get_by_text("2 min",exact=True)).to_be_visible()
                p.screenshot(path=str(OUT/"dashboard-test.jpg"),quality=90,animations="disabled",clip={"x":0,"y":0,"width":1024,"height":307})
                # Capture a single real widget at compact size, before/after an empty state.
                p2=browser.new_page(viewport={"width":700,"height":425},locale="en-GB",device_scale_factor=1)
                p2.on("pageerror",lambda e: errors.append(str(e)))
                p2.goto(base+"/")
                expect(p2.get_by_text("Planned works",exact=False)).to_be_visible(timeout=22000)
                board=p2.locator(".dh-idfm").first
                assert board.evaluate("(el) => el.scrollWidth <= el.clientWidth")
                board.screenshot(path=str(OUT/"departures-compact-test.jpg"),quality=92,animations="disabled")
                p.goto(base+"/edit")
                expect(p.locator(".ed-grid")).to_be_visible(timeout=12000)
                assert not errors, errors
                print("PASS: real DashHub dashboard, 3 departures, scheduled label, predicted time, traffic alert, compact card, editor")
        except Exception:
            log.seek(0)
            print(log.read()[-6000:], file=sys.stderr)
            raise
        finally:
            proc.terminate()
            proc.wait(timeout=10)
