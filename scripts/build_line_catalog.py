import json
import re
import sys
from pathlib import Path

source, output = map(Path, sys.argv[1:3])
catalog = {}
for row in json.loads(source.read_text(encoding="utf-8")):
    ref, label = row["id_line"], row["name_line"]
    mode = row["transportmode"]
    if not ref or not re.fullmatch(r"C\d+", ref) or not label:
        continue
    if mode == "rail":
        mode = "rer" if row["transportsubmode"] == "local" else "train"
    colors = [row["colourweb_hexa"], row["textcolourweb_hexa"]]
    colors = [value.lower() if value and re.fullmatch(r"[a-fA-F0-9]{6}", value) else "" for value in colors]
    entry = [label.strip(), mode or "", *colors]
    if ref in catalog and catalog[ref] != entry:
        raise ValueError(f"Conflicting metadata for {ref}")
    catalog[ref] = entry
output.write_text(json.dumps(catalog, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
