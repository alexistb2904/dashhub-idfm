import gzip
import json
import sys
from collections import defaultdict
from pathlib import Path


def main():
    stops, relations = (json.loads(Path(path).read_text(encoding="utf-8-sig")) for path in sys.argv[1:3])
    output = Path(__file__).resolve().parents[1] / "stop-relations"
    output.mkdir(exist_ok=True)
    for old in output.glob("*.json.gz"):
        old.unlink()
    parents = defaultdict(set)
    for row in stops + relations:
        quay = str(row.get("arrid") or "")
        if not quay.isascii() or not quay.isdecimal():
            continue
        for key in ("zdaid", "zdcid"):
            area = str(row.get(key) or "")
            if area.isascii() and area.isdecimal():
                parents[quay].add(area)
    ordered = sorted((key, sorted(values)) for key, values in parents.items())
    for i in range(0, len(ordered), 5000):
        payload = json.dumps(ordered[i:i + 5000], separators=(",", ":")).encode()
        (output / f"{i // 5000:02}.json.gz").write_bytes(gzip.compress(payload, mtime=0))


if __name__ == "__main__":
    main()
