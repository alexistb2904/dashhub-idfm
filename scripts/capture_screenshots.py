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
    line = params.get("LineRef", {"STIF:StopArea:SP:90001:":"STIF:Line::C01742:", "STIF:StopArea:SP:90002:":"STIF:Line::C01743:"}.get(params.get("MonitoringRef"),"STIF:Line::C01371:"))
    stop = params.get("MonitoringRef", "")
    if stop in {"STIF:StopPoint:Q:420561:", "STIF:StopPoint:Q:420562:"}:
        line = "STIF:Line::C01199:"
    if product == "general-message":
        items = []
        if line.endswith("389:"):
            return {"Siri":{"ServiceDelivery":{"GeneralMessageDelivery":[{
                "Status":False,"ErrorCondition":{"InvalidDataReferencesError":{"Description":"Fixture: unsupported route"}}}]}}}
        if line.endswith("666:"):
            return {"Siri":{"ServiceDelivery":{"GeneralMessageDelivery":[{
                "Status":False,"ErrorCondition":{"NoInfoForTopicError":{"Description":"Fixture: no information"}}}]}}}
        if line not in {"STIF:Line::C01742:","STIF:Line::C01108:","STIF:Line::C01385:"}:
            items = [{"InfoMessageIdentifier":{"value":line},
                      "InfoChannelRef":{"value":"Perturbation" if line.endswith("371:") else "Information"},
                      "ValidUntilTime":stamp(now+3600),
                      "Content":{"Message":[{"MessageText":"Planned works from 22:30. No service between Châtelet and Gare de Lyon."}]}}]
        kind, payload = "GeneralMessageDelivery", {"InfoMessage":items}
    elif product == "requete-ligne":
        route = ["Châtelet","Concorde","Hôtel de Ville","Louvre–Rivoli","Palais Royal","Tuileries"]
        journeys = []
        for n, delay in enumerate((25, 130, 575)):
            calls = [{"StopPointRef":{"value":"STIF:StopArea:SP:42587:" if i == 0 else "STIF:StopPoint:Q:"+str(9000+i)+":"},
                      "StopPointName":[{"value":name}],
                      ("ExpectedDepartureTime" if n < 2 else "AimedDepartureTime"):stamp(now+delay+i*75)}
                     for i,name in enumerate(route)]
            journeys.append({"LineRef":{"value":line},"DestinationName":[{"value":"La Défense"}],
                             "PublishedLineName":[{"value":"M1"}],"EstimatedCalls":{"EstimatedCall":calls}})
        kind, payload = "EstimatedTimetableDelivery", {"EstimatedJourneyVersionFrame":[{"EstimatedVehicleJourney":journeys}]}
    else:
        offset = 0 if stop.endswith("42587:") else 125 if stop.endswith("90001:") else 280
        destination = {"C01742": "Cergy-le-Haut", "C01743": "Robinson"}.get(line.split(":")[-2], "La Défense")
        if stop.endswith("420562:"):
            destination = "Gare de Gennevilliers - RER"
        rows = [(line, destination)] * 3
        items = [{"MonitoredVehicleJourney":{"LineRef":{"value":route}, "DestinationName":[{"value":destination}],
                  "MonitoredCall":{("ExpectedDepartureTime" if i < 2 else "AimedDepartureTime"):stamp(now+delay+offset)}}}
                  for i,(delay,(route,destination)) in enumerate(zip((25,130,575), rows))]
        kind, payload = "StopMonitoringDelivery", {"MonitoredStopVisit":items}
    return {"Siri":{"ServiceDelivery":{kind:[{"Status":True,**payload}]}}}

def with_fixture(self):
    discover(self)
    plugin = self.plugins["idfm"]
    module = sys.modules[plugin.__class__.__module__]
    module.request = fake
    def no_live_global(*args):
        raise AssertionError("This capture fixture must not call PRIM")
    module.request_projection = no_live_global
    module.INTERVAL = 1
    plugin.interval = 2

import sys
import psutil
try:
    psutil.net_if_addrs()
except PermissionError:
    from dashhub.routes import network
    network._interfaces = lambda: []
Host.discover = with_fixture
web.serve()
'''
with tempfile.TemporaryDirectory(prefix="idfm-capture-") as data:
    root = Path(data)
    folder = root / "extensions/idfm"
    folder.mkdir(parents=True)
    (root / "plugins").mkdir()
    for name in ("plugin.py","network_plan.py","bulk_stream.py","dashhub.json","widget.js","widget.css","line-catalog.json","line-details.json.gz"):
        shutil.copyfile(EXT / name, folder / name)
    shutil.copytree(EXT / "locales", folder / "locales")
    shutil.copytree(EXT / "stop-catalog", folder / "stop-catalog")
    shutil.copytree(EXT / "direction-catalog", folder / "direction-catalog")
    shutil.copytree(EXT / "stop-relations", folder / "stop-relations")
    (root / "plugins/idfm.json").write_text(json.dumps({"key":"fixture-only","whole1":True,"line1":"STIF:Line::C01371:",
        "stop1":"STIF:StopArea:SP:42587:","name1":"Châtelet",
        "name2":"Châtelet–Les Halles","stop2":"STIF:StopArea:SP:90001:","line2":"STIF:Line::C01742:",
        "name3":"Saint-Michel–Notre-Dame","stop3":"STIF:StopArea:SP:90002:","line3":"STIF:Line::C01743:"}))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port=sock.getsockname()[1]
    (root / "settings.json").write_text(json.dumps({"onboarded":True,"pc_ip":"127.0.0.1","port":port,"opted":["idfm"],"language":"en",
        "disabled":[p.name for p in (CORE/"plugins").iterdir()]}))
    def tile(kind, x, y, w, h, slot="1"):
        return dict(id=f"{kind}-{slot}", type=f"idfm.{kind}", x=x,y=y,w=w,h=h,slot=slot)
    widgets = [tile("departures",0,0,8,6), tile("stops",8,0,7,6), tile("status",15,0,5,3),
               tile("next",15,3,5,3), tile("traffic",0,6,8,6), tile("line",8,6,12,6)]
    portrait = [tile("next",0,0,6,5), tile("status",6,0,6,5), tile("departures",0,5,12,4),
                tile("stops",0,9,12,5), tile("traffic",0,14,12,4), tile("line",0,18,12,6)]
    signals = [tile("status",0,0,5,4,"1"),tile("status",5,0,5,4,"2"),tile("status",10,0,5,4,"3"),
               tile("next",15,0,5,4,"1")]
    overview = dict(id="overview", name="Network overview", icon="map-pin", cols=10, rows=6, widgets=[
        dict(id="overview-status",type="idfm.status",x=0,y=0,w=10,h=12,lines=[
            {"value":f"STIF:Line::{ref}:"} for ref in
            ("C01371","C01742","C01736","C01389","C01108","C02666","C01385")]),
        dict(id="overview-traffic",type="idfm.traffic",x=10,y=0,w=10,h=6,lines=[
            {"value":f"STIF:Line::{ref}:"} for ref in ("C01371","C01742","C01389")]),
        dict(id="overview-line",type="idfm.line",x=10,y=6,w=10,h=6,lines=[{"value":"STIF:Line::C01371:"}])])
    (root / "deck.json").write_text(json.dumps({"pages":[
        dict(id="demo",name="Commute",icon="clock",cols=10,rows=6,widgets=widgets),
        dict(id="signals",name="Service signals",icon="alert",cols=10,rows=6,widgets=signals),
        dict(id="portrait",name="Mobile commute",icon="clock",cols=6,rows=12,widgets=portrait),
        dict(id="picker",name="Line picker",icon="clock",cols=10,rows=6,widgets=[
            dict(id="picker-status",type="idfm.status",x=0,y=0,w=8,h=6),
            dict(id="picker-stop",type="idfm.next",x=8,y=0,w=8,h=6)]), overview],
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
                sizes = [(320,568), (360,800), (390,844), (600,1024), (768,1024), (800,480), (960,540),
                         (1024,600), (1280,720), (1366,768), (1920,1080), (2560,1440), (3840,2160)]

                def resize_matrix(theme):
                    last_layout = None
                    for width, height in sizes:
                        p.set_viewport_size({"width":width, "height":height})
                        layout = "portrait" if width < height else "demo"
                        if layout != last_layout:
                            p.goto(base + "/?pages=" + layout)
                            last_layout = layout
                        expect(p.locator(".dh-idfm")).to_have_count(6, timeout=12000)
                        expect(p.locator(".dh-idfm--next .dh-idfm-time")).to_be_visible(timeout=12000)
                        assert p.locator(".dh-idfm").evaluate_all("""boards => boards.every(el => {
                            const r = el.getBoundingClientRect();
                            return r.left >= 0 && r.right <= innerWidth + 1 && el.scrollWidth <= el.clientWidth + 1;
                        })"""), (theme, width, height)
                        assert p.locator(".dh-idfm--departures .dh-idfm-time").evaluate_all(
                            "(times) => new Set(times.map(el => getComputedStyle(el).color)).size"
                        ) == 3, (theme, width, height)
                        assert p.locator(".dh-idfm--status, .dh-idfm--next").evaluate_all("""boards => boards.every(el => {
                            const header = el.querySelector("header").getBoundingClientRect();
                            const content = el.querySelector(".dh-idfm-status, .dh-idfm-next").getBoundingClientRect();
                            const footer = el.querySelector("footer");
                            return content.top >= header.bottom - 1 &&
                                (!footer?.getClientRects().length || content.bottom <= footer.getBoundingClientRect().top + 1);
                        })"""), ("vertical overlap", theme, width, height)
                        if (width, height) == (390,844) and theme == "light":
                            p.screenshot(path=str(OUT/"dashboard-portrait-test.jpg"), quality=86, animations="disabled")
                        print(f"PASS {theme} {width}x{height}", flush=True)

                if "--picker-only" not in sys.argv:
                    p.goto(base+"/?pages=demo")
                    expect(p.locator(".dh-idfm--line").get_by_text("Concorde")).to_be_visible(timeout=22000)
                    expect(p.locator(".dh-idfm--departures li")).to_have_count(3)
                    expect(p.locator(".dh-idfm--departures [aria-label='Metro 1']")).to_have_count(3)
                    expect(p.locator(".dh-idfm--departures").get_by_text("Scheduled")).to_be_visible()
                    expect(p.locator(".dh-idfm--departures").get_by_text("Due", exact=True)).to_be_visible()
                    expect(p.locator(".dh-idfm--departures").get_by_text("3 min", exact=True)).to_be_visible()
                    expect(p.locator(".dh-idfm--traffic").get_by_text("Planned works",exact=False)).to_be_visible()
                    expect(p.locator(".dh-idfm--stops li")).to_have_count(3)
                    expect(p.locator(".dh-idfm--status [data-status=disrupted]")).to_be_visible()
                    assert p.locator(".dh-idfm footer").first.inner_text().startswith("Updated")
                    assert not p.locator(".dh-idfm").first.inner_text().count("Source")
                    p.screenshot(path=str(OUT/"dashboard-dark-test.jpg"), quality=86, animations="disabled")
                    dark = p.locator(".dh-idfm-status").evaluate("(el) => getComputedStyle(el).color")
                    resize_matrix("dark")
                    p.set_viewport_size({"width":1024,"height":600})

                    p.goto(base+"/edit")
                    expect(p.locator(".ed-grid")).to_be_visible(timeout=12000)
                    p.get_by_role("button", name="Settings", exact=True).click()
                    p.get_by_role("tab", name="Appearance", exact=True).click()
                    p.get_by_role("radio", name="Light", exact=True).click()
                    expect(p.locator("html[data-light]")).to_be_attached()
                    p.keyboard.press("Escape")
                    expect(p.locator(".save.saved")).to_be_attached()
                    p.goto(base+"/?pages=demo")
                    expect(p.locator("html[data-light]")).to_be_attached()
                    expect(p.locator(".dh-idfm--line").get_by_text("Concorde")).to_be_visible()
                    light = p.locator(".dh-idfm-status").evaluate("(el) => getComputedStyle(el).color")
                    assert dark != light
                    p.screenshot(path=str(OUT/"dashboard-light-test.jpg"), quality=86, animations="disabled")

                    resize_matrix("light")
                    p.set_viewport_size({"width":760,"height":430})
                    p.goto(base+"/?pages=signals")
                    expect(p.locator(".dh-idfm-status[data-status=notices]")).to_be_visible(timeout=14000)
                    expect(p.locator(".dh-idfm-status[data-status=clear]")).to_be_visible()
                    expect(p.locator(".dh-idfm-status[data-status=disrupted]")).to_be_visible()
                    assert p.locator(".dh-idfm-status svg path").evaluate_all("(paths) => new Set(paths.map(p => p.getAttribute('d'))).size") == 3
                    assert p.locator(".dh-idfm-status").evaluate_all("(nodes) => new Set(nodes.map(n => getComputedStyle(n).color)).size") == 3
                    assert p.locator(".dh-idfm").evaluate_all("(boards) => boards.every(el=>el.scrollWidth <= el.clientWidth + 1)")
                    p.screenshot(path=str(OUT/"status-compact-test.jpg"), quality=87, animations="disabled",
                                 clip={"x":0,"y":0,"width":760,"height":169})
                    for badge, expected in (("Metro 1", "rgb(255, 190, 0)"), ("RER A", "rgb(255, 20, 0)"), ("RER B", "rgb(60, 145, 220)")):
                        icon = p.locator(".dh-idfm--status").get_by_role("img", name=badge, exact=True)
                        expect(icon).to_be_visible()
                        expect(icon.locator(".dh-idfm-index")).to_have_css("background-color", expected)
                p.set_viewport_size({"width":1280,"height":800})
                p.goto(base + "/edit")
                p.get_by_role("button", name="Line picker", exact=True).click()
                p.locator(".ed-tile").first.click()
                inspector = p.locator(".ed-right")
                add = inspector.locator(".field").filter(has=p.get_by_text("Lines", exact=True)).get_by_role("button", name="Add", exact=True)
                for label in ("Métro 1", "RER A"):
                    add.click()
                    lookup = p.get_by_role("textbox", name="Search the list", exact=True)
                    lookup.fill(label)
                    p.get_by_role("option").filter(has=p.locator(".select-text").and_(p.get_by_text(label, exact=True))).click(timeout=5000)
                expect(inspector.get_by_role("button", name="Remove Métro 1")).to_be_visible()
                expect(inspector.get_by_role("button", name="Remove RER A")).to_be_visible()
                expect(p.locator(".save.saved")).to_be_attached()
                expect(p.locator(".ed-tile .dh-idfm-group")).to_have_count(2, timeout=10000)
                p.locator(".ed-tile").nth(1).click()
                def pick(field, query, label=None):
                    inspector.get_by_role("button", name=field, exact=True).click(timeout=5000)
                    p.get_by_role("textbox", name="Search the list", exact=True).fill(query)
                    result = p.get_by_role("option").filter(has=p.locator(".select-text").and_(
                        p.get_by_text(label or query, exact=True)))
                    result.first.click(timeout=6500)

                pick("Line", "M1")
                pick("Towards", "La Défense")
                pick("Stop", "Châtelet", "Châtelet · Paris")
                expect(inspector.get_by_role("button", name="Stop", exact=True)).to_contain_text("Châtelet · Paris")
                expect(inspector.get_by_role("button", name="Towards", exact=True)).to_contain_text("La Défense")
                expect(p.locator(".save.saved")).to_be_attached()
                expect(p.locator(".ed-tile .dh-idfm--next .dh-idfm-time")).to_be_visible(timeout=14000)
                expect(p.locator(".save.saved")).to_be_attached()
                p.goto(base + "/?pages=picker")
                expect(p.locator(".dh-idfm-group")).to_have_count(2, timeout=10000)
                expect(p.locator(".dh-idfm-group").get_by_text("Disruption reported")).to_be_visible(timeout=14000)
                expect(p.locator(".dh-idfm-group").get_by_text("No disruptions reported")).to_be_visible()
                expect(p.locator(".dh-idfm--next .dh-idfm-time")).to_be_visible()
                print("PASS: editor saves a line, direction and stop through native searchable pickers", flush=True)
                p.set_viewport_size({"width":1024,"height":600})
                p.goto(base + "/?pages=overview")
                board = p.locator(".dh-idfm--status .dh-idfm-group")
                expect(board).to_have_count(7, timeout=10000)
                for mode in ("metro","rer","train","tram","bus","cableway","funicular"):
                    expect(board.locator("[data-mode=" + mode + "] svg")).to_be_visible()
                expect(board.get_by_text("No disruptions reported").first).to_be_visible(timeout=30000)
                expect(board.get_by_text("Route not covered", exact=True)).to_be_visible(timeout=30000)
                expect(board.get_by_text("No traffic data", exact=True)).to_be_visible(timeout=30000)
                expect(board.get_by_text("Disruption reported")).to_be_visible(timeout=30000)
                p.screenshot(path=str(OUT/"transport-modes-test.jpg"), quality=86, animations="disabled")
                print("PASS: traffic outcomes and all seven transport modes rendered", flush=True)
                p.set_viewport_size({"width":1280,"height":800})
                p.goto(base + "/edit")
                p.get_by_role("button", name="Line picker", exact=True).click()
                p.locator(".ed-tile").nth(1).click()
                pick("Line", "178", "Bus 178")
                pick("Towards", "La Défense")
                inspector.get_by_role("button", name="Stop", exact=True).click(timeout=5000)
                p.get_by_role("textbox", name="Search the list", exact=True).fill("Deslandes")
                target = p.get_by_role("option").filter(has_text="Deslandes - Caboeufs")
                expect(target).to_have_count(1, timeout=8000)
                expect(target).to_contain_text("La Défense")
                target.click()
                expect(p.locator(".save.saved")).to_be_attached()
                p.goto(base + "/?pages=picker")
                expect(p.locator(".dh-idfm--next").get_by_role("img", name="Bus 178")).to_be_visible(timeout=14000)
                expect(p.locator(".dh-idfm--next").get_by_text("La Défense", exact=True)).to_be_visible()
                print("PASS: bus 178 offers one Deslandes–Caboeufs platform towards La Défense", flush=True)
                assert not errors, errors
                if "--picker-only" not in sys.argv:
                    print("PASS: six widgets, three countdown tones, service states and both themes at 13 viewport sizes")
        except Exception:
            log.seek(0)
            print(log.read()[-6000:], file=sys.stderr)
            raise
        finally:
            proc.terminate()
            proc.wait(timeout=10)
