import gzip
import json
import re
import sys
from pathlib import Path

source, dest = map(Path, sys.argv[1:3])
dest.mkdir(exist_ok=True)
groups = {}
for row in json.loads(source.read_text(encoding="utf-8")):
    match = re.fullmatch(r"IDFM:(monomodalStopPlace:)?(\d{1,14})", row["stop_id"] or "")
    if not match or not row["stop_name"]:
        continue
    use_area, ident = match.groups()
    ref = f"STIF:StopArea:SP:{ident}:" if use_area else f"STIF:StopPoint:Q:{ident}:"
    name, town = row["stop_name"], row["nom_commune"] or ""
    groups.setdefault(ref, (name, town, set()))[2].add(row["mode"] or "")
items = sorted(groups.items())
for start in range(0, len(items), 3500):
    data = [[ref, name, town, sorted(modes)] for ref, (name, town, modes) in items[start:start + 3500]]
    (dest / f"{start // 3500:02}.json.gz").write_bytes(gzip.compress(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0))
