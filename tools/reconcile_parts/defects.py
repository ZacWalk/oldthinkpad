"""Locate formatting defects left over from the original KB capture.

The capture flattened several constructs that the source manuals rendered as
tables or flowcharts:

  ascii-rule      a run of dashes acting as a table rule, stranded in a <p>,
                  <li> or <td> - the surrounding table was flattened away
  pre-data-table  two-column data (LED colour -> meaning) dumped into a
                  <pre class="data-table"> instead of a real <table>
  ascii-box       "+---+" decision boxes from a manual flowchart
  ascii-pipe      "| ... |" table rows collapsed into a paragraph or callout
  ragged-table    a real <table> whose rows disagree on cell count
  headerless      a real <table> with no <th> at all

Report only; nothing here rewrites a file.

    python -m tools.reconcile_parts.defects
    python -m tools.reconcile_parts.defects --page 2620
    python -m tools.reconcile_parts.defects --packets    # per-page review packets
"""
from __future__ import annotations

import argparse
import collections
from dataclasses import dataclass, asdict
import json
from pathlib import Path
import re

from bs4 import BeautifulSoup

PARTS_DIR = Path("web/templates/parts")
PACKET_PATH = Path("tools/defect_packets.json")
SECTIONS_PATH = Path("web/data/parts_pdf_sections.json")
WORKLIST_PATH = Path("tools/repair_worklist.json")

# What settling each defect kind actually requires.
NEEDS = {
    "fragment-table": "rebuild-table",
    "pre-data-table": "rebuild-table",
    "ascii-pipe": "rebuild-table",
    "ascii-box": "rebuild-flowchart",
    "ragged-table": "review",
    "headerless-table": "add-header",
}

ASCII_BOX = re.compile(r"\+-{3,}\+")
ASCII_RULE = re.compile(r"-{20,}")
ASCII_PIPE = re.compile(r"\|.*\|")

MAX_CONTEXT = 600


@dataclass
class Defect:
    code: str
    kind: str
    section_id: str
    section_title: str
    element: str
    line: int
    context: str


def _section_of(el) -> tuple[str, str]:
    article = el.find_parent("article", class_="doc-section")
    if not article:
        return "", ""
    heading = article.find("h3", class_="doc-section-title")
    title = ""
    if heading:
        copy = BeautifulSoup(str(heading), "html.parser")
        for a in copy.find_all("a", class_="anchor-link"):
            a.extract()
        title = " ".join(copy.get_text(" ", strip=True).split())
    return article.get("id") or "", title


def _span(cell, name: str) -> int:
    try:
        return max(1, int(cell.get(name, 1)))
    except (TypeError, ValueError):
        return 1


def grid_widths(table) -> list[int]:
    """Columns each row occupies once colspan and rowspan are honoured.

    Counting raw cells reported every table with a merged cell as ragged - a
    two-column FRU table whose action spans both columns, or a parts list whose
    index number covers two rows - burying the genuinely shredded tables.
    """
    widths: list[int] = []
    pending: dict[int, int] = {}  # column -> further rows a rowspan above still covers
    for row in (tr for tr in table.find_all("tr") if tr.find_parent("table") is table):
        covered = {column for column, rows in pending.items() if rows > 0}
        pending = {column: rows - 1 for column, rows in pending.items() if rows > 1}
        column = 0
        for cell in row.find_all(["td", "th"], recursive=False):
            while column in covered:
                column += 1
            colspan, rowspan = _span(cell, "colspan"), _span(cell, "rowspan")
            if rowspan > 1:
                for spanned in range(column, column + colspan):
                    pending[spanned] = rowspan - 1
            column += colspan
        widths.append(max([column, *(c + 1 for c in covered)]))
    return widths


def scan(path: Path) -> list[Defect]:
    source = path.read_text(encoding="utf-8")
    offset = source.partition("{% raw %}")[0].count("\n")
    inner = source.partition("{% raw %}")[2].partition("{% endraw %}")[0]
    soup = BeautifulSoup(inner, "html.parser")
    for a in soup.find_all("a", class_="anchor-link"):
        a.extract()

    out: list[Defect] = []

    def add(el, kind: str):
        section_id, title = _section_of(el)
        cls = " ".join(el.get("class") or [])
        out.append(
            Defect(
                path.stem,
                kind,
                section_id,
                title,
                f"<{el.name}{(' class=' + cls) if cls else ''}>",
                offset + (el.sourceline or 1),
                " ".join(el.get_text(" ", strip=True).split())[:MAX_CONTEXT],
            )
        )

    for el in soup.find_all(["p", "li", "td", "th", "pre", "div"]):
        if el.find(["p", "li", "td", "th", "pre"]):
            continue
        text = el.get_text("\n", strip=True)
        if el.name == "pre" and "data-table" in (el.get("class") or []):
            add(el, "pre-data-table")
        elif ASCII_BOX.search(text):
            add(el, "ascii-box")
        elif len(ASCII_PIPE.findall(text)) >= 2:
            add(el, "ascii-pipe")
        elif ASCII_RULE.search(text):
            add(el, "ascii-rule")

    for table in soup.find_all("table"):
        counts = grid_widths(table)
        ragged = bool(counts) and len(set(counts)) > 1
        headerless = table.find("th") is None
        # A shredded fragment table is both at once; report it once so the
        # totals reflect distinct sites rather than double-counting.
        if ragged and headerless:
            add(table, "fragment-table")
        elif ragged:
            add(table, "ragged-table")
        elif headerless:
            add(table, "headerless-table")

    return out


def worklist() -> list[dict]:
    """Remaining defects, each tagged with the manual page that can settle it."""
    sections_map = (
        json.loads(SECTIONS_PATH.read_text(encoding="utf-8")) if SECTIONS_PATH.exists() else {}
    )
    rows = []
    for path in sorted(PARTS_DIR.glob("*.html")):
        for d in scan(path):
            entry = asdict(d)
            hit = (sections_map.get(d.code, {}) or {}).get(d.section_id) or []
            entry["manual"] = (
                f"{hit[0]['pdf']} p.{hit[0]['page']}" if hit else "(no linked manual page)"
            )
            entry["needs"] = NEEDS.get(d.kind, "review")
            rows.append(entry)
    rows.sort(key=lambda r: (r["needs"] != "data-recovery", r["code"], r["line"]))
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--page", help="restrict to one machine type, e.g. 2620")
    parser.add_argument("--packets", action="store_true", help="write per-page review packets")
    parser.add_argument("--worklist", action="store_true", help="write the prioritised repair worklist")
    parser.add_argument("--kind", help="restrict to one defect kind")
    args = parser.parse_args(argv)

    paths = sorted(PARTS_DIR.glob("*.html"))
    if args.page:
        paths = [p for p in paths if p.stem == args.page]

    all_defects: list[Defect] = []
    for path in paths:
        all_defects.extend(scan(path))
    if args.kind:
        all_defects = [d for d in all_defects if d.kind == args.kind]

    by_kind = collections.Counter(d.kind for d in all_defects)
    by_page = collections.Counter(d.code for d in all_defects)
    print(f"total defects: {len(all_defects)}")
    print("\nby kind:")
    for kind, n in by_kind.most_common():
        print(f"  {n:5}  {kind}")
    print("\nby page:")
    for code, n in by_page.most_common():
        print(f"  {code}: {n}")

    if args.page or args.kind:
        print("\ninstances:")
        for d in all_defects:
            print(f"\n  {d.code}:{d.line} [{d.kind}] {d.element} in #{d.section_id}")
            print(f"    {d.context[:240]}")

    if args.packets:
        packets: dict[str, list[dict]] = collections.defaultdict(list)
        for d in all_defects:
            packets[d.code].append(asdict(d))
        PACKET_PATH.write_text(json.dumps(packets, indent=2), encoding="utf-8")
        print(f"\nwrote {PACKET_PATH} ({len(packets)} pages)")

    if args.worklist:
        rows = worklist()
        WORKLIST_PATH.write_text(json.dumps(rows, indent=2), encoding="utf-8")
        grounded = sum(1 for r in rows if not r["manual"].startswith("("))
        print("\nby work needed:")
        for need, n in collections.Counter(r["needs"] for r in rows).most_common():
            print(f"  {n:5}  {need}")
        print(f"\n{grounded}/{len(rows)} defects have a manual page to check against")
        print(f"wrote {WORKLIST_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
