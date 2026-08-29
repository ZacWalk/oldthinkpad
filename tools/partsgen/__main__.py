"""Generate the machine service references.

    python -m tools.partsgen            # every machine, lookups and drawings
    python -m tools.partsgen 2630 2610  # just these pages (lookups untouched)

Reads golden.csv, web/data/models/*.json, web/data/library_documents.json and
the PDFs in web/static/pdf/. Writes web/templates/parts/<mt>.html, the SVG
drawings under web/static/images/parts/ and, on a full run, the lookup
indexes web/data/fru_index.csv and web/data/post_codes.csv.
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import shutil
import sys
import time

from . import lookups, specs
from .manual import build_part
from .page import page
from .render import ART_DIR, Art
from .sources import SOURCES

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
PARTS_DIR = WEB / "templates" / "parts"
DATA = WEB / "data"


def _write_csv(path: Path, columns: list[str], rows: list[dict]) -> None:
    rows = sorted({tuple(r[c] for c in columns): r for r in rows}.values(),
                  key=lambda r: tuple(str(r[c]) for c in columns))
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("machines", nargs="*", help="machine types to build (default: all)")
    args = parser.parse_args(argv)

    sys.path.insert(0, str(ROOT))
    from web.main import MACHINE_FAMILIES, MACHINES, load_model_spec  # noqa: E402

    families = {key: title for key, title, _ in MACHINE_FAMILIES}
    catalogue = {m.mt: m for m in MACHINES}
    library = json.loads((DATA / "library_documents.json").read_text(encoding="utf-8"))["documents"]
    wanted = args.machines or list(catalogue)
    unknown = [mt for mt in wanted if mt not in catalogue or mt not in SOURCES]
    if unknown:
        print(f"no catalogue entry or sources for: {', '.join(unknown)}", file=sys.stderr)
        return 2
    full = not args.machines
    if full:
        shutil.rmtree(ART_DIR, ignore_errors=True)
    art = Art()
    fru, post = [], []
    for mt in wanted:
        started = time.time()
        machine = catalogue[mt]
        sources = SOURCES[mt]
        types = machine.types or (mt,)
        parts = [build_part(part) for part in sources.parts]
        html = page(machine, families[machine.family], load_model_spec(mt), specs.load(types),
                    sources, parts, library, art)
        (PARTS_DIR / f"{mt}.html").write_text(html, encoding="utf-8", newline="\n")
        fru += lookups.fru_rows(mt, parts)
        post += lookups.post_rows(mt, parts)
        sections = sum(1 for part in parts for _ in part.walk())
        print(f"{mt} {machine.name}: {sections} sections, {len(html) // 1024} KB "
              f"({time.time() - started:.1f}s)")
    if full:
        _write_csv(DATA / "fru_index.csv", lookups.FRU_COLUMNS, fru)
        _write_csv(DATA / "post_codes.csv", lookups.POST_COLUMNS, post)
        print(f"{len(art.written)} drawings, {len(fru)} FRU listings, {len(post)} error-code entries")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
