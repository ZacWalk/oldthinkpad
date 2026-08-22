"""Phase D: link machine-type pages to the PDF library.

Two levels of cross-reference are produced:

  web/data/parts_pdf_links.json      MT code -> [pdf filename]  (page level)
  web/data/parts_pdf_sections.json   MT code -> section id -> [{pdf, page}]

main.py already loads the first file via load_parts_pdf_links() and renders
`related_pdfs`; it simply never existed. The second is new and gives per-section
deep links (`/static/pdf/<file>#page=N`).

Both are regenerated artefacts - never hand-edit them.

    python -m tools.reconcile_parts.crossref            # report only
    python -m tools.reconcile_parts.crossref --write
"""
from __future__ import annotations

import argparse
import collections
from dataclasses import dataclass
import json
from pathlib import Path
import re

from bs4 import BeautifulSoup

from .canonical import clean_heading_text
from .pdf_index import load as load_pdf_index
from .textnorm import fold

PARTS_DIR = Path("web/templates/parts")
PARTS_MD = Path("parts.md")
LINKS_PATH = Path("web/data/parts_pdf_links.json")
SECTIONS_PATH = Path("web/data/parts_pdf_sections.json")

# A page must contribute at least this much text to be deep-link worthy.
MIN_PAGE_CHARS = 200
# Minimum heading-word overlap for a section -> page match.
MIN_HEADING_HITS = 3
# Keep the "related manuals" list on a part page useful rather than exhaustive.
MAX_PDFS_PER_CODE = 6
MIN_LINK_SCORE = 6
# A service reference wants the maintenance manual first; a marketing brochure
# names the model just as prominently but cannot answer a service question.
CATEGORY_BONUS = {
    "Hardware Maintenance Manuals": 60,
    "Reference": 10,
    "Marketing Materials": -20,
}


@dataclass
class Link:
    code: str
    filename: str
    score: int
    why: str


def load_model_names() -> dict[str, list[str]]:
    """MT code -> model names, parsed from parts.md ('2619 - ThinkPad 355')."""
    names: dict[str, list[str]] = {}
    if not PARTS_MD.exists():
        return names
    for line in PARTS_MD.read_text(encoding="utf-8").splitlines():
        match = re.match(r"\s*-\s*\[(\d{4})\s*-\s*(.+?)\]", line)
        if not match:
            continue
        code, label = match.group(1), match.group(2)
        label = re.sub(r"\b(IBM|ThinkPad)\b", " ", label)
        models = re.findall(r"\b\d{3}[A-Za-z]{0,3}\b|\b[A-Z]\d{2}\s*[A-Z]{0,2}\b", label)
        names[code] = [m.strip() for m in models if m.strip()]
    return names


def score_documents(codes: list[str], index: dict) -> dict[str, list[Link]]:
    """Match each MT code to PDFs by explicit code in title/body, then model name."""
    library = json.loads(Path("web/data/library_documents.json").read_text(encoding="utf-8"))
    titles = {d["filename"]: d.get("title", "") for d in library["documents"]}
    categories = {d["filename"]: d.get("category", "") for d in library["documents"]}
    # main.py hides alias entries from the library, so linking to one would show
    # the raw filename and list the same manual twice.
    aliases = {
        d["filename"]: d["alias_of"] for d in library["documents"] if d.get("alias_of")
    }
    models = load_model_names()

    links: dict[str, list[Link]] = collections.defaultdict(list)
    for doc in index["documents"]:
        filename = doc["filename"]
        title = titles.get(filename, "")
        body_hits = collections.Counter(
            code for page in doc["page_texts"] for code in page["mt_codes"]
        )
        for code in codes:
            score, why = 0, []
            if code in title:
                score += 100
                why.append("MT code in title")
            pages_hit = body_hits.get(code, 0)
            # The omnibus volumes (tpvol1-3, vol4hmm) cover many machines and
            # only ever identify them by MT code in the body.
            if pages_hit >= 2:
                score += min(pages_hit * 3, 30)
                why.append(f"MT code on {pages_hit} pages")
            for model in models.get(code, []):
                if re.search(rf"\b{re.escape(model)}\b", title):
                    score += 40
                    why.append(f"model {model} in title")
                    break
            if score >= MIN_LINK_SCORE:
                bonus = CATEGORY_BONUS.get(categories.get(filename, ""), 0)
                if bonus:
                    why.append(categories[filename])
                links[code].append(
                    Link(code, aliases.get(filename, filename), score + bonus, "; ".join(why))
                )

    for code in links:
        links[code].sort(key=lambda link: -link.score)
        seen: set[str] = set()
        deduped = [l for l in links[code] if not (l.filename in seen or seen.add(l.filename))]
        links[code] = deduped[:MAX_PDFS_PER_CODE]
    return links


def _sections(path: Path) -> list[tuple[str, str, str]]:
    inner = path.read_text(encoding="utf-8").partition("{% raw %}")[2].partition("{% endraw %}")[0]
    soup = BeautifulSoup(inner, "html.parser")
    out = []
    for article in soup.find_all("article", class_="doc-section"):
        heading = article.find("h3", class_="doc-section-title")
        if not heading or not article.get("id"):
            continue
        copy = BeautifulSoup(str(heading), "html.parser")
        for anchor in copy.find_all("a", class_="anchor-link"):
            anchor.extract()
        figure = article.select_one("a.img-full img")
        image = str(figure.get("src", "")).rsplit("/", 1)[-1] if figure else ""
        title = clean_heading_text(" ".join(copy.get_text(" ", strip=True).split()))
        out.append((str(article["id"]), title, image))
    return out


# Words too generic to identify a page.
STOPWORDS = {"the", "and", "of", "to", "a", "for", "in", "is", "on", "or", "this", "how", "run"}

# Generated from golden.csv, not lifted from one manual page, so it gets no link.
UNLINKED_SECTIONS = {"product-overview"}
# The early 380 and the XD/Z manuals use identical bookmarks for different cases.
# Identify verified figures by the embedded image, not by a mutable section ID.
FIGURE_PAGES = {
    "1ad943ad3831.gif": {("tpvol3.pdf", 261), ("vol4hmm.pdf", 113)},
    "d775a09ebc46.gif": {("tpvol3.pdf", 262), ("vol4hmm.pdf", 114)},
    "4e3fd95ace45.gif": {("tpvol3.pdf", 263), ("vol4hmm.pdf", 115)},
}
# A machine type in a bookmark title: "ThinkPad 340x (IBM 2610)", "Dock II (3546)".
MACHINE_TYPE_IN_TITLE = re.compile(r"\(\s*(?:IBM\s+)?(\d{4})\b")


def chapter_owners(index: dict, codes: list[str]) -> dict[str, list[tuple[int, int, set[str]]]]:
    """PDF -> [(first page, last page, owning MT codes)] for each machine chapter.

    The omnibus volumes repeat one heading per machine chapter - tpvol2 has a
    "General Checkout" bookmark in each of its six machine chapters - so the
    first chapter used to win every tie and a 701 section linked to the 340's
    procedure. A chapter belongs to the machine types whose code or model
    names appear in its title. One naming another machine type ("ThinkPad
    350 (2618)", "Dock II (3546)") is closed to every page here; one naming
    none ("Common Devices Checkout") is shared and stays open to all.

    Chapters are the shallowest bookmark level that names at least two of
    these machines: level 1 in tpvol2-3 and vol4hmm, level 2 in tpvol1, whose
    single top-level entry is the whole manual.
    """
    models = load_model_names()
    patterns = {
        code: [rf"\b{code}\b"] + [rf"(?<![0-9A-Za-z]){re.escape(m)}[A-Za-z]{{0,3}}(?![0-9A-Za-z])"
                                  for m in models.get(code, [])]
        for code in codes
    }

    def owners_of(title: str) -> set[str]:
        owned = {code for code, pats in patterns.items() if any(re.search(p, title) for p in pats)}
        if not owned and MACHINE_TYPE_IN_TITLE.search(title):
            owned = {"other machine type"}
        return owned

    spans: dict[str, list[tuple[int, int, set[str]]]] = {}
    for doc in index["documents"]:
        levels: dict[int, list[tuple[int, str]]] = collections.defaultdict(list)
        for mark in doc.get("bookmarks", []):
            levels[mark.get("level", 1)].append((mark["page"], mark["title"]))
        level = next((lv for lv in sorted(levels)
                      if sum(1 for _, title in levels[lv] if owners_of(title) & set(codes)) >= 2), None)
        if level is None:
            continue
        tops = sorted(levels[level])
        last_page = max((p["page"] for p in doc["page_texts"]), default=tops[-1][0])
        chapters = []
        for i, (start, title) in enumerate(tops):
            end = max(start, tops[i + 1][0] - 1 if i + 1 < len(tops) else last_page)
            owners = owners_of(title)
            if not owners:
                # "ThinkPad SelectaDock Docking" names no machine type, but its
                # own bookmarks do ("Parts Listing SelectaDock (3547)").
                inner = {match.group(1)
                         for deeper, marks in levels.items() if deeper > level
                         for page, inner_title in marks if start <= page <= end
                         for match in [MACHINE_TYPE_IN_TITLE.search(inner_title)] if match}
                if inner:
                    owners = (inner & set(codes)) or {"other machine type"}
            chapters.append((start, end, owners))
        spans[doc["filename"]] = chapters
    return spans


def _in_own_chapter(chapters: list[tuple[int, int, set[str]]] | None, page: int, code: str) -> bool:
    for start, end, owners in chapters or []:
        if start <= page <= end:
            return not owners or code in owners
    return True


def section_page_links(code: str, docs: list[Link], index: dict,
                       chapters: dict[str, list[tuple[int, int, set[str]]]] | None = None) -> dict[str, list[dict]]:
    """Match section headings to manual pages, preferring embedded bookmarks.

    Bookmarks are authoritative. Text matching is only a fallback for the 35
    PDFs that have no outline, and it must skip contents pages - those quote
    every heading in the manual and would otherwise win every match. Matches in
    another machine's chapter of an omnibus volume are discarded.
    """
    chapters = chapters or {}
    wanted = {link.filename for link in docs}
    selected = [d for d in index["documents"] if d["filename"] in wanted]

    marks = [
        (doc["filename"], mark["page"], fold(mark["title"]))
        for doc in selected
        for mark in doc.get("bookmarks", [])
        if fold(mark["title"]) and _in_own_chapter(chapters.get(doc["filename"]), mark["page"], code)
    ]
    pages = [
        (doc["filename"], page["page"], fold(page["text"]))
        for doc in selected
        if not doc.get("bookmarks")
        for page in doc["page_texts"]
        if page["chars"] >= MIN_PAGE_CHARS and not page.get("is_toc")
    ]

    result: dict[str, list[dict]] = {}
    # Several manuals carry the same heading - "1070 Keyboard Unit" appears in both
    # the 770 manual and the omnibus volume that documents the 760. Prefer the
    # manual that matched this machine most strongly, or the link points at
    # another model's procedure.
    affinity = {link.filename: link.score for link in docs}
    for section_id, title, image in _sections(PARTS_DIR / f"{code}.html"):
        if section_id in UNLINKED_SECTIONS:
            continue
        key = fold(title)
        terms = [w for w in key.split() if w not in STOPWORDS and len(w) > 2]
        if not key or len(terms) < 2:
            continue

        hits = [
            {"pdf": filename, "page": page_no, "score": 100 if mark == key else 80, "via": "bookmark"}
            for filename, page_no, mark in marks
            if mark == key or (len(key) > 8 and key in mark)
        ]
        if not hits:
            for filename, page_no, text in pages:
                if key in text:
                    hits.append({"pdf": filename, "page": page_no, "score": 60, "via": "text"})
                elif sum(1 for t in terms if t in text) == len(terms) and len(terms) >= MIN_HEADING_HITS:
                    hits.append({"pdf": filename, "page": page_no, "score": 30, "via": "text"})
        if image in FIGURE_PAGES:
            hits = [h for h in hits if (h["pdf"], h["page"]) in FIGURE_PAGES[image]]
        if hits:
            hits.sort(key=lambda h: (-h["score"], -affinity.get(h["pdf"], 0), h["pdf"], h["page"]))
            result[section_id] = hits[:3]
    return result


SOURCE_LINK_RE = re.compile(r"\n[ \t]*<p class=\"mt-source\">.*?</p>", re.DOTALL)


def inject_source_links(code: str, sections: dict[str, list[dict]], titles: dict[str, str]) -> int:
    """Write a 'see the manual' deep link into each matched section heading.

    Section markup lives inside the template's {% raw %} block, so Jinja cannot
    render it from a context variable - the link has to be in the file. Existing
    injections are stripped first so this stays idempotent.
    """
    path = PARTS_DIR / f"{code}.html"
    source = SOURCE_LINK_RE.sub("", path.read_text(encoding="utf-8"))
    injected = 0

    for section_id, hits in sections.items():
        best = hits[0]
        anchor = re.search(
            rf"<article class=\"doc-section\"\s+id=\"{re.escape(section_id)}\">", source
        )
        if not anchor:
            continue
        end = source.find("</h3>", anchor.end())
        if end == -1:
            continue
        end += len("</h3>")

        line_start = source.rfind("\n", 0, anchor.start()) + 1
        indent = re.match(r"[ \t]*", source[line_start:]).group(0) + "  "
        label = titles.get(best["pdf"], best["pdf"])
        link = (
            f"\n{indent}<p class=\"mt-source\">"
            f"<a href=\"/static/pdf/{best['pdf']}#page={best['page']}\" "
            f"target=\"_blank\" rel=\"noopener\">Source: {label}, p.{best['page']}</a></p>"
        )
        source = source[:end] + link + source[end:]
        injected += 1

    path.write_text(source, encoding="utf-8")
    return injected


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="write the JSON artefacts")
    parser.add_argument(
        "--inject", action="store_true", help="write per-section source links into the templates"
    )
    args = parser.parse_args(argv)

    index = load_pdf_index()
    codes = sorted(p.stem for p in PARTS_DIR.glob("*.html"))
    links = score_documents(codes, index)

    print(f"machine types      : {len(codes)}")
    print(f"types with a match : {len(links)}")
    total = sum(len(v) for v in links.values())
    print(f"MT -> PDF links    : {total}")
    for code in codes:
        entries = links.get(code, [])
        label = ", ".join(f"{link.filename}({link.score})" for link in entries[:3]) or "-"
        print(f"  {code}: {len(entries):2}  {label}")

    chapters = chapter_owners(index, codes)
    sections = {code: section_page_links(code, links.get(code, []), index, chapters) for code in codes}
    deep = sum(len(v) for v in sections.values())
    print(f"\nsection deep links : {deep} sections matched to a manual page")

    if args.write:
        LINKS_PATH.parent.mkdir(parents=True, exist_ok=True)
        LINKS_PATH.write_text(
            json.dumps({c: [link.filename for link in v] for c, v in sorted(links.items())}, indent=2),
            encoding="utf-8",
        )
        SECTIONS_PATH.write_text(
            json.dumps({c: v for c, v in sorted(sections.items()) if v}, indent=2),
            encoding="utf-8",
        )
        print(f"wrote {LINKS_PATH} and {SECTIONS_PATH}")

    if args.inject:
        library = json.loads(Path("web/data/library_documents.json").read_text(encoding="utf-8"))
        titles = {d["filename"]: d.get("title", d["filename"]) for d in library["documents"]}
        total = sum(inject_source_links(code, sections.get(code, {}), titles) for code in codes)
        print(f"injected {total} section source links")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
