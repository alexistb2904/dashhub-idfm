"""Pack only the files needed by DashHub; never include runtime settings."""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
FILES = ("dashhub.json", "plugin.py", "widget.js", "widget.css", "line-catalog.json", "line-details.json.gz", "locales/fr.json",
         "locales/en.json", "README.md", "LICENSE")
out = ROOT / "dist" / "dashhub-idfm.zip"
out.parent.mkdir(exist_ok=True)
with ZipFile(out, "w", ZIP_DEFLATED) as z:
    for name in (*FILES, *(str(f.relative_to(ROOT)) for f in sorted((ROOT / "stop-catalog").glob("*.json.gz")))):
        z.write(ROOT / name, "idfm/" + name)
print(out)
