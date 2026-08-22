"""Generate the "Start Here" triage panel at the top of each machine page.

A reader arriving at one of these pages has a broken laptop and a symptom, not
a section name. This builds a symptom router - "won't power on" -> the power
checkout on *that* machine - plus the machine's vital statistics and its linked
manuals.

The same manuals used to be listed three times over (a "Related Service Manuals"
aside, the header's "Related Documents" badges and a "Manuals:" line under Start
Here). The header badges are now the only list, carrying the union of the
crossref links and whatever the page already named.

Every route is resolved against the sections that page actually has, so no link
is ever emitted to a section that does not exist (verify.py E5 enforces this).
Machines with no entry-point section are reported so the gap is visible rather
than silently missing.

    python -m tools.reconcile_parts.intro --dry-run
    python -m tools.reconcile_parts.intro --apply
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import re
import sys

from bs4 import BeautifulSoup

from .canonical import clean_heading_text
from .structure import classify

PARTS_DIR = Path("web/templates/parts")
LINKS_PATH = Path("web/data/parts_pdf_links.json")

PANEL_RE = re.compile(r"[ \t]*<nav class=\"mt-triage\".*?</nav>\n?", re.DOTALL)
DOCS_RE = re.compile(r"[ \t]*<div class=\"mt-docs\">.*?</div>\n?", re.DOTALL)
DOC_LINK_RE = re.compile(
    r"<a href=\"/static/pdf/(?P<file>[^\"]+)\"[^>]*>(?P<title>.*?)</a>", re.DOTALL
)
HEADER_END = re.compile(r"</header>")
# The header prints its own section count; verify.py E9 fails if it drifts.
# Some pages wrap the number, e.g. "<strong>1</strong> section available", so
# allow a closing tag between the digits and the word.
SECTION_COUNT_RE = re.compile(r"(?P<num>\d+)(?P<mid>(?:\s*</strong>)?\s+)(?P<word>sections?)\b")

# symptom -> ordered candidate matchers against section headings.
ROUTES: list[tuple[str, list[re.Pattern[str]]]] = [
    ("Not sure where to start", [
        re.compile(r"^general checkout$", re.I),
        re.compile(r"^checkout guide$", re.I),
        re.compile(r"^what to do first$", re.I),
        re.compile(r"^read this first$", re.I),
    ]),
    ("Won't power on / no lights", [
        re.compile(r"^power systems? checkout$", re.I),
        re.compile(r"^checking the ac adapter$", re.I),
        re.compile(r"^power[- ]related symptoms$", re.I),
    ]),
    ("Battery won't charge or hold", [
        re.compile(r"^checking the battery pack$", re.I),
        re.compile(r"^checking operational charging$", re.I),
        re.compile(r"^battery pack", re.I),
    ]),
    ("Beeps on startup", [
        re.compile(r"^beep symptoms$", re.I),
        re.compile(r"^no[- ]beep symptoms$", re.I),
    ]),
    ("Error code on screen", [
        re.compile(r"^numeric error codes$", re.I),
        re.compile(r"^error messages$", re.I),
        re.compile(r"error code", re.I),
    ]),
    ("Blank or faulty display", [
        re.compile(r"^external display self[- ]test$", re.I),
        re.compile(r"^lcd[- ]related symptoms$", re.I),
    ]),
    ("Keyboard or TrackPoint fault", [
        re.compile(r"^trackpoint (ii|iii) checkout$", re.I),
        re.compile(r"keyboard.*checkout", re.I),
    ]),
    ("Works intermittently", [re.compile(r"^intermittent problems$", re.I)]),
    ("Symptom not listed", [
        re.compile(r"^symptom[- ]to[- ]fru index$", re.I),
        re.compile(r"^undetermined problems$", re.I),
    ]),
    ("Taking it apart", [
        re.compile(r"^fru removals and replacements$", re.I),
        re.compile(r"^removals and replacements$", re.I),
        re.compile(r"^screw size chart$", re.I),
    ]),
    ("Need a part number", [
        re.compile(r"^parts listing$", re.I),
        re.compile(r"parts list", re.I),
        re.compile(r"fru p/?n", re.I),
    ]),
]


@dataclass
class Page:
    code: str
    title: str
    sections: list[tuple[str, str]]
    manuals: list[str]


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def read_page(path: Path) -> Page:
    source = path.read_text(encoding="utf-8")
    inner = source.partition("{% raw %}")[2].partition("{% endraw %}")[0]
    soup = BeautifulSoup(inner, "html.parser")

    sections = []
    for article in soup.find_all("article", class_="doc-section"):
        heading = article.find("h3", class_="doc-section-title")
        if not heading or not article.get("id"):
            continue
        copy = BeautifulSoup(str(heading), "html.parser")
        for anchor in copy.find_all("a", class_="anchor-link"):
            anchor.extract()
        sections.append((article["id"], clean_heading_text(" ".join(copy.get_text(" ", strip=True).split()))))

    h1 = soup.find("h1")
    title = " ".join(h1.get_text(" ", strip=True).split()) if h1 else path.stem
    return Page(path.stem, title, sections, [])


def build_routes(page: Page) -> list[tuple[str, str, str]]:
    out = []
    used: set[str] = set()
    for label, patterns in ROUTES:
        for pattern in patterns:
            match = next(
                ((sid, title) for sid, title in page.sections
                 if sid not in used and pattern.search(title)),
                None,
            )
            if match:
                used.add(match[0])
                out.append((label, match[0], match[1]))
                break
    return out


def build_docs(docs: list[dict], indent: str) -> str:
    inner = indent + "  "
    lines = [f'{indent}<div class="mt-docs">', f"{inner}<h2>Related Documents</h2>", f"{inner}<ul>"]
    for meta in docs:
        lines.append(
            f'{inner}  <li><a href="/static/pdf/{meta["filename"]}" target="_blank" '
            f'rel="noopener">{_escape(meta.get("title") or meta["filename"])}</a></li>'
        )
    lines.append(f"{inner}</ul>")
    lines.append(f"{indent}</div>")
    return "\n".join(lines)


def merge_docs(source: str, linked: list[dict]) -> list[dict]:
    """Crossref's ranked links first, then any document only the page itself named."""
    merged = list(linked)
    seen = {meta["filename"] for meta in merged}
    block = DOCS_RE.search(source)
    for match in DOC_LINK_RE.finditer(block.group(0) if block else ""):
        filename = match.group("file")
        if filename in seen:
            continue
        seen.add(filename)
        title = " ".join(BeautifulSoup(match.group("title"), "html.parser").get_text(" ").split())
        merged.append({"filename": filename, "title": title or filename})
    return merged


def build_panel(page: Page, indent: str) -> str:
    routes = build_routes(page)
    inner = indent + "  "
    lines = [f'{indent}<nav class="mt-triage" aria-label="Where to start">']
    lines.append(f'{inner}<h2 class="mt-triage-heading">Start Here</h2>')

    if routes:
        lines.append(f'{inner}<ul class="mt-triage-list">')
        for label, section_id, title in routes:
            lines.append(
                f'{inner}  <li><span class="mt-triage-symptom">{_escape(label)}</span>'
                f'<a href="#{section_id}">{_escape(title)}</a></li>'
            )
        lines.append(f"{inner}</ul>")
    else:
        lines.append(
            f'{inner}<p class="mt-triage-empty">This machine has no service '
            f"checkout sections on file. The documents listed above are the best starting point.</p>"
        )

    lines.append(f"{indent}</nav>")
    return "\n".join(lines)


def apply_panel(path: Path, linked: list[dict]) -> int:
    source = PANEL_RE.sub("", path.read_text(encoding="utf-8"))
    docs = merge_docs(source, linked)
    source = DOCS_RE.sub("", source)
    page = read_page(path)

    header = HEADER_END.search(source)
    if not header:
        raise ValueError("no </header> to anchor the panel to")

    count = len(page.sections)
    head, tail = source[: header.start()], source[header.start() :]
    source = (
        SECTION_COUNT_RE.sub(
            lambda m: f"{count}{m.group('mid')}{'section' if count == 1 else 'sections'}",
            head,
            count=1,
        )
        + tail
    )

    header = HEADER_END.search(source)
    line_start = source.rfind("\n", 0, header.start()) + 1
    indent = re.match(r"[ \t]*", source[line_start:]).group(0)

    if docs:
        source = source[:line_start] + build_docs(docs, indent + "  ") + "\n" + source[line_start:]
        header = HEADER_END.search(source)

    panel = build_panel(page, indent)
    end = header.end()
    source = source[:end] + "\n" + panel + source[end:]
    path.write_text(source, encoding="utf-8")
    return len(build_routes(page))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="write the panels")
    parser.add_argument("--dry-run", action="store_true", help="report without writing")
    args = parser.parse_args(argv)
    if not (args.apply or args.dry_run):
        parser.error("choose --dry-run or --apply")

    links = json.loads(LINKS_PATH.read_text(encoding="utf-8")) if LINKS_PATH.exists() else {}
    library = json.loads(Path("web/data/library_documents.json").read_text(encoding="utf-8"))
    meta_by_name = {d["filename"]: d for d in library["documents"]}

    gaps = []
    for path in sorted(PARTS_DIR.glob("*.html")):
        page = read_page(path)
        linked = [meta_by_name.get(f, {"filename": f, "title": f}) for f in links.get(path.stem, [])]
        docs = merge_docs(path.read_text(encoding="utf-8"), linked)
        routes = build_routes(page)
        if not routes:
            gaps.append(path.stem)
        if args.apply:
            apply_panel(path, linked)
        print(f"  {path.stem}: {len(routes):2} routes, {len(docs)} document(s)"
              f"{'   <-- no routes' if not routes else ''}")

    if gaps:
        print(f"\nmachines with no triage route: {', '.join(gaps)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
