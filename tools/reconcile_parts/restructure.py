"""Rewrite the parts templates into the canonical structure from structure.py.

Three changes per page:

  1. Sections are moved into the group structure.py assigns them, emptying the
     four "group-addl-*" catch-alls that held 74% of the content.
  2. Groups are emitted in CANONICAL_ORDER, so a reader meets the machine, then
     where to start, then checks, before reference material and safety text.
  3. The table of contents is rebuilt as group -> sections, exposing all 1079
     sections. Previously it carried one link per group and 77% of sections
     could not be reached at all.

Article source is moved byte-for-byte and never re-indented: `<pre>` blocks in
these pages render whitespace literally, so touching indentation would corrupt
the ASCII wiring diagrams.

    python -m tools.reconcile_parts.restructure --dry-run
    python -m tools.reconcile_parts.restructure --apply
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
import re
import sys

from bs4 import BeautifulSoup

from .canonical import clean_heading_text
from .structure import CANONICAL_ORDER, GROUP_LABELS, classify

PARTS_DIR = Path("web/templates/parts")

# Tags in these templates may wrap across lines, so match attributes loosely.
GROUP_OPEN = re.compile(r'<section\b[^>]*\bclass="[^"]*\bdoc-group\b[^"]*"[^>]*>')
SECTION_ANY = re.compile(r"<section\b[^>]*>|</section>", re.IGNORECASE)
ARTICLE_OPEN = re.compile(r'<article\b[^>]*\bclass="[^"]*\bdoc-section\b[^"]*"[^>]*>')
ARTICLE_ID = re.compile(r'\bid="([^"]+)"')
NAV_BLOCK = re.compile(r'([ \t]*)<nav\b[^>]*\bclass="[^"]*\bmt-toc-nav\b[^"]*"[^>]*>.*?</nav>', re.DOTALL)

GROUP_INDENT = " " * 8
TOC_INDENT = " " * 10


@dataclass
class Article:
    section_id: str
    title: str
    source: str
    source_group: str
    target_group: str = ""


def _split_raw(source: str) -> tuple[str, str, str]:
    pre, _, rest = source.partition("{% raw %}")
    inner, _, post = rest.partition("{% endraw %}")
    return pre + "{% raw %}", inner, "{% endraw %}" + post


def _match_close(text: str, open_end: int) -> int:
    """Index just past the </section> closing the tag that ended at open_end."""
    depth = 1
    for m in SECTION_ANY.finditer(text, open_end):
        depth += -1 if m.group(0).startswith("</") else 1
        if depth == 0:
            return m.end()
    raise ValueError("unbalanced <section> in doc-group")


def _articles_in(block: str) -> list[tuple[str, str]]:
    out = []
    for m in ARTICLE_OPEN.finditer(block):
        id_match = ARTICLE_ID.search(m.group(0))
        if not id_match:
            raise ValueError(f"<article> without an id: {m.group(0)[:80]!r}")
        end = block.find("</article>", m.end())
        if end == -1:
            raise ValueError(f"unclosed <article> #{id_match.group(1)}")
        out.append((id_match.group(1), block[m.start() : end + len("</article>")]))
    return out


def _heading_of(article_source: str) -> str:
    soup = BeautifulSoup(article_source, "html.parser")
    h = soup.find("h3", class_="doc-section-title")
    if not h:
        return ""
    for a in h.find_all("a", class_="anchor-link"):
        a.extract()
    return clean_heading_text(" ".join(h.get_text(" ", strip=True).split()))


def parse_page(inner: str) -> tuple[int, int, list[Article]]:
    """Return (region_start, region_end, articles) for the doc-group region."""
    opens = list(GROUP_OPEN.finditer(inner))
    if not opens:
        raise ValueError("no <section class='doc-group'> found")

    articles: list[Article] = []
    region_start = opens[0].start()
    # Start at the beginning of the line so the region's own indentation is
    # replaced rather than prefixed to the GROUP_INDENT that build_groups emits.
    line_start = inner.rfind("\n", 0, region_start) + 1
    if not inner[line_start:region_start].strip():
        region_start = line_start
    region_end = region_start
    for m in opens:
        if m.start() < region_end:
            continue  # already consumed inside a previous group
        group_id = ARTICLE_ID.search(m.group(0))
        source_group = group_id.group(1) if group_id else ""
        close = _match_close(inner, m.end())
        region_end = max(region_end, close)
        for section_id, source in _articles_in(inner[m.end() : close]):
            title = _heading_of(source)
            articles.append(Article(section_id, title, source, source_group))

    between = inner[region_start:region_end]
    stray = GROUP_OPEN.sub("", between)
    for a in articles:
        stray = stray.replace(a.source, "", 1)
    stray = stray.replace("</section>", "")
    if stray.strip():
        raise ValueError(f"unexpected content between groups: {stray.strip()[:120]!r}")

    return region_start, region_end, articles


def build_groups(articles: list[Article]) -> str:
    ordered: dict[str, list[Article]] = {}
    for a in articles:
        ordered.setdefault(a.target_group, []).append(a)

    parts = []
    for group in CANONICAL_ORDER:
        members = ordered.get(group)
        if not members:
            continue
        parts.append(f'{GROUP_INDENT}<section class="doc-group" id="{group}">\n')
        for a in members:
            parts.append(a.source + "\n")
        parts.append(f"{GROUP_INDENT}</section>\n")
    return "".join(parts).rstrip("\n")


def build_toc(articles: list[Article], indent: str) -> str:
    grouped: dict[str, list[Article]] = {}
    for a in articles:
        grouped.setdefault(a.target_group, []).append(a)

    inner_indent = indent + "  "
    lines = [f'{indent}<nav class="mt-toc-nav" aria-label="Document contents">']
    lines.append(f'{inner_indent}<h2 class="mt-toc-heading">Contents</h2>')
    for group in CANONICAL_ORDER:
        members = grouped.get(group)
        if not members:
            continue
        lines.append(f'{inner_indent}<div class="toc-block">')
        lines.append(f"{inner_indent}  <p>{GROUP_LABELS[group]}</p>")
        lines.append(f"{inner_indent}  <ul>")
        for a in members:
            label = _escape(a.title)
            lines.append(f'{inner_indent}    <li><a href="#{a.section_id}">{label}</a></li>')
        lines.append(f"{inner_indent}  </ul>")
        lines.append(f"{inner_indent}</div>")
    lines.append(f"{indent}</nav>")
    return "\n".join(lines)


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def restructure(path: Path) -> tuple[int, int, int]:
    source = path.read_text(encoding="utf-8")
    pre, inner, post = _split_raw(source)

    region_start, region_end, articles = parse_page(inner)
    for a in articles:
        a.target_group = classify(a.title, a.source_group)
        if a.target_group not in CANONICAL_ORDER:
            a.target_group = "group-reference"

    moved = sum(1 for a in articles if a.target_group)
    new_region = build_groups(articles)
    inner = inner[:region_start] + new_region + inner[region_end:]

    nav = NAV_BLOCK.search(inner)
    if not nav:
        raise ValueError("no <nav class='mt-toc-nav'> found")
    before_links = len(re.findall(r"<a\b", nav.group(0)))
    inner = inner[: nav.start()] + build_toc(articles, nav.group(1)) + inner[nav.end() :]

    path.write_text(pre + inner + post, encoding="utf-8")
    return len(articles), moved, len(articles) - before_links


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="*", help="restrict to specific template basenames")
    parser.add_argument("--apply", action="store_true", help="write the restructured templates")
    parser.add_argument("--dry-run", action="store_true", help="parse and report without writing")
    args = parser.parse_args(argv)

    paths = sorted(PARTS_DIR.glob("*.html"))
    if args.files:
        wanted = set(args.files)
        paths = [p for p in paths if p.name in wanted]

    if not (args.apply or args.dry_run):
        parser.error("choose --dry-run or --apply")

    total_sections = total_new_links = 0
    for path in paths:
        try:
            if args.dry_run:
                _, inner, _ = _split_raw(path.read_text(encoding="utf-8"))
                _, _, articles = parse_page(inner)
                print(f"  {path.name:12} {len(articles):4} sections parsed cleanly")
                total_sections += len(articles)
            else:
                count, _, new_links = restructure(path)
                total_sections += count
                total_new_links += new_links
                print(f"  {path.name:12} {count:4} sections, +{new_links} TOC links")
        except ValueError as exc:
            print(f"  {path.name:12} FAILED: {exc}", file=sys.stderr)
            return 1

    print(f"\n{total_sections} sections across {len(paths)} pages")
    if args.apply:
        print(f"{total_new_links} sections newly reachable from a TOC")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
