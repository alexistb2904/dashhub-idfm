import csv
import gzip
import json
import re
import sys
from collections import defaultdict
from io import TextIOWrapper
from pathlib import Path
from zipfile import ZipFile


def stop_ref(ident):
    match = re.fullmatch(r"IDFM:(monomodalStopPlace:)?(\d{1,14})", ident)
    if not match:
        return None
    return ("A" if match[1] else "Q") + match[2]


def rows(archive, table):
    with archive.open(table + ".txt") as member:
        yield from csv.reader(TextIOWrapper(member, encoding="utf-8-sig"))


def build(archive, dest, known):
    trips, heads = {}, defaultdict(set)
    iterator = rows(archive, "trips")
    header = next(iterator)
    route_col, trip_col, head_col = (header.index(k) for k in ("route_id", "trip_id", "trip_headsign"))
    for row in iterator:
        route = row[route_col].removeprefix("IDFM:")
        head = " ".join(row[head_col].split())
        if route in known and head and len(head) <= 140:
            trips[row[trip_col]] = (route, head)
            heads[route].add(head)

    stops = defaultdict(set)
    ends = {}
    mapped = {}
    iterator = rows(archive, "stop_times")
    header = next(iterator)
    trip_col, stop_col, seq_col, pickup_col = (
        header.index(k) for k in ("trip_id", "stop_id", "stop_sequence", "pickup_type"))
    for row in iterator:
        tid = row[trip_col]
        if (journey := trips.get(tid)) is None:
            continue
        sid = row[stop_col]
        if sid not in mapped:
            mapped[sid] = stop_ref(sid)
        ref = mapped[sid]
        if not ref:
            continue
        seq = int(row[seq_col])
        if tid not in ends or seq > ends[tid][0]:
            ends[tid] = (seq, ref)
        if row[pickup_col] != "1":
            stops[journey].add(ref)

    terminals = defaultdict(set)
    for tid, (_, ref) in ends.items():
        terminals[trips[tid]].add(ref)
    output = {}
    for route, names in heads.items():
        services = {}
        for name in sorted(names):
            board = stops.get((route, name))
            if board:
                services[name] = [sorted(board), sorted(terminals[(route, name)])]
        if services:
            output[route] = services

    dest.mkdir(exist_ok=True)
    for old in dest.glob("*.json.gz"):
        old.unlink()
    chunk, shard = {}, 0
    for route, values in sorted(output.items()):
        chunk[route] = values
        if len(chunk) >= 70:
            write(dest, shard, chunk)
            chunk, shard = {}, shard + 1
    if chunk:
        write(dest, shard, chunk)
    print(f"{len(output)} routes, {sum(map(len, output.values()))} directions, {len(stops)} service groups")


def write(dest, index, entries):
    data = json.dumps(entries, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    (dest / f"{index:02}.json.gz").write_bytes(gzip.compress(data, mtime=0))


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    with ZipFile(sys.argv[1]) as archive:
        build(archive, root / "direction-catalog", json.loads((root / "line-catalog.json").read_text()))
