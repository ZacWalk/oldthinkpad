"""Merge runs of sections that are really one figure list.

The capture emitted some parts lists as a separate section per figure: 9546
carries nine consecutive articles titled "Model 760 LCD Parts List - 1..9", each
holding a single scan and a one-line caption. Rendered, that is nine identical
headings, nine table-of-contents entries and roughly 9,400 px of scrolling for
what the manual printed as one list.

This merges such a run into one section whose figures sit in a grid, so narrow
portrait scans (typically 260-340 px wide in a 990 px column) sit beside each
other instead of stacked.

A run only qualifies when every member has the same base title, carries an
image, and holds almost no prose - anything with real text is left alone.

    python -m tools.reconcile_parts.figures
    python -m tools.reconcile_parts.figures --apply
"""
from __future__ import annotations

import argparse
import collections
from pathlib import Path
import re

from bs4 import BeautifulSoup

PARTS_DIR = Path("web/templates/parts")

ARTICLE = re.compile(
    r'[ \t]*<article class="doc-section" id="(?P<id>[^"]+)">.*?</article>\n?', re.DOTALL
)
# Trailing disambiguator the generator adds, e.g. "... Parts List - 3".
SUFFIX = re.compile(r"\s*(?:—|-|–)\s*\d+\s*$")

# Above this much text a section is prose, not a figure caption.
MAX_CAPTION_CHARS = 220
MIN_RUN = 3


def _title(block: str) -> str:
    soup = BeautifulSoup(block, "html.parser")
    heading = soup.find("h3", class_="doc-section-title")
    if not heading:
        return ""
    copy = BeautifulSoup(str(heading), "html.parser")
    for anchor in copy.find_all("a", class_="anchor-link"):
        anchor.extract()
    return " ".join(copy.get_text(" ", strip=True).split())


def _caption_and_figure(block: str) -> tuple[str, str] | None:
    """Return (caption, inner html of the body) when the block is figure-only."""
    soup = BeautifulSoup(block, "html.parser")
    body = soup.find("div", class_="page-body")
    if body is None or not body.find("img"):
        return None
    text = " ".join(body.get_text(" ", strip=True).split())
    if len(text) > MAX_CAPTION_CHARS:
        return None
    return text, "".join(str(c) for c in body.contents).strip()


def find_runs(source: str):
    blocks = [(m.group("id"), m.group(0), m.start(), m.end()) for m in ARTICLE.finditer(source)]
    runs = []
    i = 0
    while i < len(blocks):
        base = SUFFIX.sub("", _title(blocks[i][1]))
        j = i
        while j + 1 < len(blocks) and SUFFIX.sub("", _title(blocks[j + 1][1])) == base and base:
            j += 1
        if j - i + 1 >= MIN_RUN:
            members = blocks[i : j + 1]
            parts = [_caption_and_figure(b[1]) for b in members]
            if all(parts):
                runs.append((base, members, parts))
        i = j + 1
    return runs


def build_merged(base: str, members, parts, indent: str) -> str:
    section_id = members[0][0]
    inner = indent + "  "
    lines = [f'{indent}<article class="doc-section" id="{section_id}">']
    lines.append(f'{inner}<h3 class="doc-section-title">')
    lines.append(f"{inner}  {base} <a class=\"anchor-link\"")
    lines.append(f'{inner}href="#{section_id}"')
    lines.append(f'{inner}aria-label="Permalink to {base}">#</a>')
    lines.append(f"{inner}</h3>")
    lines.append(f'{inner}<div class="page-body">')
    lines.append(f'{inner}  <div class="figure-grid">')
    for (caption, figure), member in zip(parts, members):
        lines.append(f'{inner}    <figure class="figure-item">')
        lines.append(f"{inner}      {figure}")
        if caption:
            lines.append(f"{inner}      <figcaption>{caption}</figcaption>")
        lines.append(f"{inner}    </figure>")
    lines.append(f"{inner}  </div>")
    lines.append(f"{inner}</div>")
    lines.append(f"{indent}</article>")
    return "\n".join(lines)


def process(path: Path, apply: bool) -> list[tuple[str, int]]:
    source = path.read_text(encoding="utf-8")
    runs = find_runs(source)
    if not runs:
        return []

    report = []
    for base, members, parts in reversed(runs):  # right-to-left keeps offsets valid
        start, end = members[0][2], members[-1][3]
        line_start = source.rfind("\n", 0, start) + 1
        indent = re.match(r"[ \t]*", source[line_start:]).group(0)
        merged = build_merged(base, members, parts, indent)
        report.append((base, len(members)))
        if apply:
            source = source[:start] + merged + "\n" + source[end:]
    if apply:
        path.write_text(source, encoding="utf-8")
    return list(reversed(report))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="merge the runs")
    args = parser.parse_args(argv)

    total = collections.Counter()
    for path in sorted(PARTS_DIR.glob("*.html")):
        for base, count in process(path, args.apply):
            total["runs"] += 1
            total["sections"] += count
            print(f"  {path.stem}: {count} sections -> 1   {base[:60]}")
    if not total:
        print("  no figure-only runs found")
    else:
        print(f"\n{total['runs']} runs, {total['sections']} sections merged into {total['runs']}")
        if not args.apply:
            print("(report only - pass --apply)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
