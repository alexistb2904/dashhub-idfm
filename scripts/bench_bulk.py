import gzip
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from statistics import median
from time import perf_counter

FIELD = "Siri.ServiceDelivery.EstimatedTimetableDelivery.item.EstimatedJourneyVersionFrame.item.EstimatedVehicleJourney"
WANTED = {"L000", "L001", "L002"}


def fixture(path, lines=200):
    journeys = [
        {"LineRef": f"L{line:03}", "DestinationName": [{"value": f"Terminal {line % 17}"}],
         "EstimatedCalls": {"EstimatedCall": [
            {"StopPointRef": f"Q{(line * 30 + stop) % 7000:05}",
             "ExpectedDepartureTime": f"2026-12-07T18:{(trip + stop) % 60:02}:{(line + stop) % 60:02}+01:00",
             "DepartureStatus": "onTime"} for stop in range(30)
         ]}} for line in range(lines) for trip in range(20)
    ]
    content = {"Siri": {"ServiceDelivery": {"EstimatedTimetableDelivery": [
        {"EstimatedJourneyVersionFrame": [{"EstimatedVehicleJourney": journeys}]}]}}}
    raw = json.dumps(content, separators=(",", ":"), ensure_ascii=False).encode()
    path.write_bytes(gzip.compress(raw, compresslevel=6))
    return len(raw), len(journeys) * 30


def measure(path, approach):
    if approach == "stream":
        import ijson
    began = perf_counter()
    narrowed = []
    with gzip.open(path, "rb") as src:
        if approach == "stream":
            rows = ijson.items(src, FIELD + ".item")
        else:
            data = json.load(src)
            rows = data["Siri"]["ServiceDelivery"]["EstimatedTimetableDelivery"][0][
                "EstimatedJourneyVersionFrame"][0]["EstimatedVehicleJourney"]
        for row in rows:
            if row["LineRef"] in WANTED:
                narrowed.extend(row["EstimatedCalls"]["EstimatedCall"])
    print(json.dumps({"calls": len(narrowed), "seconds": perf_counter() - began,
                      "rss_mib": int(next(line.split()[1] for line in Path("/proc/self/status").read_text().splitlines() if line.startswith("VmHWM:"))) / 1024}))


if __name__ == "__main__":
    if len(sys.argv) > 2:
        measure(Path(sys.argv[1]), sys.argv[2])
    elif not sys.platform.startswith("linux"):
        raise SystemExit("Run this benchmark on Linux for comparable peak RSS units.")
    else:
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "mock-et.json.gz"
            size, calls = fixture(path)
            print(f"{calls} stop calls; {size:,} bytes plain; {path.stat().st_size:,} bytes gzip")
            for mode in ("full", "stream"):
                runs = [json.loads(subprocess.check_output([sys.executable, __file__, str(path), mode]))
                        for _ in range(5)]
                assert all(row["calls"] == 1800 for row in runs)
                print(mode, "median", {key: round(median(row[key] for row in runs), 3)
                                       for key in ("seconds", "rss_mib")})
