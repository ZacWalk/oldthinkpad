"""Phase C: corroborate facts in the parts templates against the manual PDFs.

The PDFs are not the source of the KB text, so they cannot arbitrate wording.
They can arbitrate *facts*. Two jobs:

  contested  - the digit divergences Phase B surfaced (4MB vs 8MB, +7.2V vs
               +8.0V). Find the manual page that covers the same passage for
               that machine and see which value it actually prints.
  frus       - FRU / part numbers in the templates, checked against the
               manuals for that machine. A number found verbatim is confirmed
               and gains a deep link; a number one OCR-confusion away from a
               real one is a likely scanning error; the rest are unverified.

    python -m tools.reconcile_parts.corroborate
    python -m tools.reconcile_parts.corroborate --json
"""
from __future__ import annotations

import argparse
import collections
from dataclasses import dataclass, asdict
import json
from pathlib import Path
import re

from bs4 import BeautifulSoup

from .canonical import clean_heading_text
from .consensus import contested_facts
from .crossref import score_documents
from .pdf_index import load as load_pdf_index
from .textnorm import FRU_RE, containment, digit_variants, fold, shingles

PARTS_DIR = Path("web/templates/parts")
REPORT_PATH = Path("tools/corroboration_report.json")

# Fraction of the passage's n-grams that must appear on a page to call it a match.
MIN_PASSAGE_OVERLAP = 0.35

NUMBERED = re.compile(r"^\d{4}\b")


@dataclass
class FactCheck:
    code: str
    section_id: str
    minority: str
    majority: str
    changes: list[str]
    verdict: str
    evidence: str


@dataclass
class FruCheck:
    code: str
    fru: str
    verdict: str
    evidence: str


def _pages_for(code: str, links, index) -> list[tuple[str, int, str]]:
    wanted = {link.filename for link in links.get(code, [])}
    return [
        (doc["filename"], page["page"], page["text"])
        for doc in index["documents"]
        if doc["filename"] in wanted
        for page in doc["page_texts"]
        if page["chars"] >= 200 and not page.get("is_toc")
    ]


def _changed_tokens(change: str) -> tuple[str, str]:
    match = re.match(r"^'(.*)' -> '(.*)'$", change)
    return (match.group(1), match.group(2)) if match else ("", "")


def check_contested(index, links) -> list[FactCheck]:
    results: list[FactCheck] = []
    candidates = contested_facts(sorted(PARTS_DIR.glob("*.html")))
    page_cache: dict[str, list[tuple[str, int, str]]] = {}

    for c in candidates:
        code = Path(c.file).stem
        pages = page_cache.setdefault(code, _pages_for(code, links, index))
        if not pages:
            results.append(FactCheck(code, c.section_id, c.minority, c.majority,
                                     c.changes, "no-manual", "no linked PDF for this machine"))
            continue

        target = shingles(c.minority, n=4)
        best, best_score = None, 0.0
        for filename, page_no, text in pages:
            score = containment(target, shingles(text, n=4))
            if score > best_score:
                best, best_score = (filename, page_no, text), score

        if best is None or best_score < MIN_PASSAGE_OVERLAP:
            results.append(FactCheck(code, c.section_id, c.minority, c.majority,
                                     c.changes, "not-found",
                                     f"no matching passage (best overlap {best_score:.2f})"))
            continue

        filename, page_no, text = best
        folded = fold(text)
        mine = them = 0
        for change in c.changes:
            a, b = _changed_tokens(change)
            if a and fold(a) in folded:
                mine += 1
            if b and fold(b) in folded:
                them += 1

        if mine and not them:
            verdict, detail = "page-value-kept", "manual agrees with this page's value"
        elif them and not mine:
            verdict, detail = "other-value-found", "manual agrees with the other pages' value"
        elif mine and them:
            verdict, detail = "both-present", "both values appear on the page"
        else:
            verdict, detail = "inconclusive", "neither value found in the matched passage"
        results.append(FactCheck(code, c.section_id, c.minority, c.majority, c.changes,
                                 verdict, f"{detail} - {filename} p.{page_no} (overlap {best_score:.2f})"))
    return results


def _page_frus(path: Path) -> set[str]:
    inner = path.read_text(encoding="utf-8").partition("{% raw %}")[2].partition("{% endraw %}")[0]
    text = BeautifulSoup(inner, "html.parser").get_text(" ", strip=True)
    return set(FRU_RE.findall(text))


def check_frus(index, links) -> list[FruCheck]:
    results: list[FruCheck] = []
    for path in sorted(PARTS_DIR.glob("*.html")):
        code = path.stem
        frus = _page_frus(path)
        if not frus:
            continue
        pages = _pages_for(code, links, index)
        located: dict[str, tuple[str, int]] = {}
        corpus: set[str] = set()
        for filename, page_no, text in pages:
            found = set(FRU_RE.findall(text))
            corpus |= found
            for fru in found:
                located.setdefault(fru, (filename, page_no))

        for fru in sorted(frus):
            if fru in corpus:
                filename, page_no = located[fru]
                results.append(FruCheck(code, fru, "confirmed", f"{filename} p.{page_no}"))
                continue
            near = sorted(digit_variants(fru) & corpus)
            if near:
                filename, page_no = located[near[0]]
                results.append(FruCheck(code, fru, "likely-ocr",
                                        f"manual has {near[0]} ({filename} p.{page_no})"))
            else:
                results.append(FruCheck(code, fru, "unverified", "not in any linked manual"))
    return results


def check_removals(index, links) -> list[dict]:
    """Check numbered removal procedures against the machine's own manual.

    IBM numbers every removal ("1060 Top Cover"), and the numbering is specific
    to a machine. A page whose 1060 is a different part from its manual's 1060
    is carrying another model's procedure, which would send a reader to the
    wrong steps.

    Only numbers that map to exactly one procedure in the manual are judged:
    the omnibus volumes document several machines and reuse every number, so an
    ambiguous match proves nothing.
    """
    bookmarks = {
        d["filename"]: [b["title"] for b in d.get("bookmarks", [])] for d in index["documents"]
    }
    out: list[dict] = []
    for path in sorted(PARTS_DIR.glob("*.html")):
        code = path.stem
        primary = next(
            (l.filename for l in links.get(code, []) if bookmarks.get(l.filename)), None
        )
        if not primary:
            continue
        groups: dict[str, set[str]] = collections.defaultdict(set)
        for title in bookmarks[primary]:
            if NUMBERED.match(title):
                groups[title.split()[0]].add(fold(title))

        inner = path.read_text(encoding="utf-8").partition("{% raw %}")[2].partition("{% endraw %}")[0]
        soup = BeautifulSoup(inner, "html.parser")
        for article in soup.find_all("article", class_="doc-section"):
            heading = article.find("h3", class_="doc-section-title")
            if not heading:
                continue
            copy = BeautifulSoup(str(heading), "html.parser")
            for anchor in copy.find_all("a", class_="anchor-link"):
                anchor.extract()
            title = clean_heading_text(" ".join(copy.get_text(" ", strip=True).split()))
            if not NUMBERED.match(title):
                continue
            number = title.split()[0]
            variants = groups.get(number)
            if not variants or fold(title) in variants or len(variants) > 1:
                continue
            out.append(
                {
                    "code": code,
                    "section_id": article.get("id") or "",
                    "page_says": title,
                    "manual_says": sorted(variants)[0],
                    "manual": primary,
                }
            )
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="write the full report to disk")
    args = parser.parse_args(argv)

    index = load_pdf_index()
    codes = sorted(p.stem for p in PARTS_DIR.glob("*.html"))
    links = score_documents(codes, index)

    facts = check_contested(index, links)
    frus = check_frus(index, links)

    print("== contested values (Phase B divergences) ==")
    for verdict, count in collections.Counter(f.verdict for f in facts).most_common():
        print(f"  {verdict:20} {count}")
    for f in facts:
        if f.verdict in {"page-value-kept", "other-value-found", "both-present"}:
            print(f"\n  {f.code} #{f.section_id}: {f.changes[:2]}")
            print(f"     {f.verdict} - {f.evidence}")

    print("\n== FRU / part numbers ==")
    counts = collections.Counter(f.verdict for f in frus)
    for verdict, count in counts.most_common():
        print(f"  {verdict:20} {count}")
    likely = [f for f in frus if f.verdict == "likely-ocr"]
    for f in likely[:20]:
        print(f"     {f.code} {f.fru}: {f.evidence}")

    removals = check_removals(index, links)
    print("\n== removal procedure numbering ==")
    if not removals:
        print("  no conflicts against a single-machine manual")
    for r in removals:
        print(f"  {r['code']} #{r['section_id']}")
        print(f"     page says   {r['page_says']!r}")
        print(f"     manual says {r['manual_says']!r}  ({r['manual']})")

    if args.json:
        REPORT_PATH.write_text(
            json.dumps({"contested": [asdict(f) for f in facts],
                        "frus": [asdict(f) for f in frus],
                        "removals": removals}, indent=2),
            encoding="utf-8",
        )
        print(f"\nwrote {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
