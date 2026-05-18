"""Derive a common page model from the corpus and measure each page against it.

The 21 machine pages are re-emissions of the same IBM Hardware Maintenance
Manual skeleton, so the corpus itself defines the expected shape: 76 section
clusters recur on 4 or more pages, covering 708 of 1079 sections.

This module builds that model empirically rather than by hand:

  * a section is CANONICAL if it appears on `MIN_PAGES` or more pages
  * each canonical section gets an expected profile from its peers - median
    text length, and whether peers normally carry a table, list or images
  * every page is then scored for MISSING canonical sections and for STUB
    sections that fall far below what their peers carry

Variance alone is not a defect: machines legitimately differ, and some sections
are meant to be short (a "Symptom-to-FRU Index" is an intro plus pointers, with
the real tables in sibling sections). So a section is only flagged as a stub
when it is far below its peers AND its peers are consistent.

    python -m tools.reconcile_parts.sectionmodel
    python -m tools.reconcile_parts.sectionmodel --page 8543
    python -m tools.reconcile_parts.sectionmodel --plan
"""
from __future__ import annotations

import argparse
import collections
from dataclasses import dataclass, asdict, field
import json
from pathlib import Path
import re
import statistics

from bs4 import BeautifulSoup

from .canonical import clean_heading_text
from .structure import classify
from .textnorm import fold

PARTS_DIR = Path("web/templates/parts")
SECTIONS_PATH = Path("web/data/parts_pdf_sections.json")
PLAN_PATH = Path("tools/section_model.json")

# A section must recur this widely before absence counts as a gap.
MIN_PAGES = 8
# At or above this, a section is expected on essentially every machine, so its
# absence is a real gap rather than a machine that simply lacks the hardware.
UNIVERSAL_PAGES = 14
# Below this fraction of the peer median, a section is a stub.
STUB_RATIO = 0.35
# Peers must agree this strongly before a missing table counts against a copy.
PEER_AGREEMENT = 0.75


def _model_key(title: str) -> str:
    """Cluster key that merges qualifier variants.

    "How to Run the Diagnostics" and "How to Run the Diagnostics (QAPlus/PRO)"
    are the same section on different machines.
    """
    base = re.sub(r"\([^)]*\)", " ", title)
    key = re.sub(r"\d+", "", fold(base)).strip()
    return SECTION_ALIASES.get(key, key)


# The corpus spans several manual generations that named the same role
# differently. Without these, a page carrying "Checkout Guide" reads as missing
# "General Checkout" even though it has exactly that section.
SECTION_ALIASES = {
    "checkout guide": "general checkout",
    "undetermined problem": "undetermined problems",
    "loading the diagnostics": "how to run the diagnostics",
    "running the diagnostics": "how to run the diagnostics",
    "how to run the advanced diagnostics": "how to run the diagnostics",
    "power system checkout": "power systems checkout",
    "power-related symptoms": "power related symptoms",
    "lcd-related symptoms": "lcd related symptoms",
    "indicator-related symptoms": "indicator related symptoms",
    "no beep symptoms": "no-beep symptoms",
    "parts list": "parts listing",
    "removals and replacements": "fru removals and replacements",
}


@dataclass
class Copy:
    code: str
    section_id: str
    title: str
    group: str
    chars: int
    tables: int
    lists: int
    imgs: int
    rows: int


@dataclass
class Expectation:
    key: str
    title: str
    group: str
    pages: int
    median_chars: int
    expects_table: bool
    expects_list: bool
    expects_image: bool
    copies: list[Copy] = field(default_factory=list)


@dataclass
class Gap:
    code: str
    kind: str
    key: str
    title: str
    group: str
    detail: str
    manual: str = ""
    severity: int = 0


def _profile(article, code: str, title: str) -> Copy:
    text = " ".join(article.get_text(" ", strip=True).split())
    return Copy(
        code=code,
        section_id=article.get("id") or "",
        title=title,
        group=classify(title, ""),
        chars=len(text),
        tables=len(article.find_all("table")),
        lists=len(article.find_all(["ul", "ol"])),
        imgs=len(article.find_all("img")),
        rows=len(article.find_all("tr")),
    )


def collect() -> dict[str, list[Copy]]:
    clusters: dict[str, list[Copy]] = collections.defaultdict(list)
    for path in sorted(PARTS_DIR.glob("*.html")):
        inner = path.read_text(encoding="utf-8").partition("{% raw %}")[2].partition("{% endraw %}")[0]
        soup = BeautifulSoup(inner, "html.parser")
        for article in soup.find_all("article", class_="doc-section"):
            heading = article.find("h3", class_="doc-section-title")
            if not heading:
                continue
            copy = BeautifulSoup(str(heading), "html.parser")
            for anchor in copy.find_all("a", class_="anchor-link"):
                anchor.extract()
            for src in copy.find_all("p", class_="mt-source"):
                src.extract()
            title = clean_heading_text(" ".join(copy.get_text(" ", strip=True).split()))
            clusters[_model_key(title)].append(_profile(article, path.stem, title))
    return clusters


def build_model(clusters: dict[str, list[Copy]]) -> dict[str, Expectation]:
    model: dict[str, Expectation] = {}
    for key, copies in clusters.items():
        pages = {c.code for c in copies}
        if len(pages) < MIN_PAGES:
            continue
        title = collections.Counter(c.title for c in copies).most_common(1)[0][0]
        group = collections.Counter(c.group for c in copies).most_common(1)[0][0]
        model[key] = Expectation(
            key=key,
            title=title,
            group=group,
            pages=len(pages),
            median_chars=int(statistics.median(c.chars for c in copies)),
            expects_table=sum(c.tables > 0 for c in copies) / len(copies) >= PEER_AGREEMENT,
            expects_list=sum(c.lists > 0 for c in copies) / len(copies) >= PEER_AGREEMENT,
            expects_image=sum(c.imgs > 0 for c in copies) / len(copies) >= PEER_AGREEMENT,
            copies=copies,
        )
    return model


def find_gaps(model: dict[str, Expectation], clusters: dict[str, list[Copy]]) -> list[Gap]:
    codes = sorted(p.stem for p in PARTS_DIR.glob("*.html"))
    sections_map = json.loads(SECTIONS_PATH.read_text(encoding="utf-8")) if SECTIONS_PATH.exists() else {}
    # Pages with almost no content were never populated; absence there is not a gap.
    page_size = collections.Counter()
    group_contents: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for copies in clusters.values():
        for c in copies:
            page_size[c.code] += 1
            group_contents[c.code][c.group] += 1

    gaps: list[Gap] = []
    for key, exp in model.items():
        present = {c.code: c for c in exp.copies}
        for code in codes:
            if page_size[code] < 10:
                continue
            copy = present.get(code)
            if copy is None:
                # Only near-universal sections are worth chasing; a machine
                # without a TV tuner should not be reported as incomplete.
                kind = "missing" if exp.pages >= UNIVERSAL_PAGES else "optional-absent"
                # An empty group is a harder gap than one that has siblings
                # covering the same ground under other names.
                siblings = group_contents[code].get(exp.group, 0)
                detail = f"{exp.pages}/21 pages have this section"
                if kind == "missing":
                    detail += f"; page has {siblings} other section(s) in {exp.group.replace('group-', '')}"
                gaps.append(
                    Gap(code, kind, key, exp.title, exp.group, detail,
                        severity=(exp.pages + (20 if not siblings else 0)) if kind == "missing" else 0)
                )
                continue

            manual = ""
            hit = (sections_map.get(code, {}) or {}).get(copy.section_id) or []
            if hit:
                manual = f"{hit[0]['pdf']} p.{hit[0]['page']}"

            if copy.chars < exp.median_chars * STUB_RATIO:
                gaps.append(
                    Gap(code, "stub", key, exp.title, exp.group,
                        f"{copy.chars} chars vs peer median {exp.median_chars}",
                        manual, severity=exp.pages + 10)
                )
            elif exp.expects_table and copy.tables == 0:
                gaps.append(
                    Gap(code, "no-table", key, exp.title, exp.group,
                        f"peers carry a table ({exp.pages} pages), this copy has none",
                        manual, severity=exp.pages)
                )
    gaps.sort(key=lambda g: (-g.severity, g.code))
    return gaps


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--page", help="restrict the gap report to one machine type")
    parser.add_argument("--model", action="store_true", help="print the derived section model")
    parser.add_argument("--plan", action="store_true", help="write tools/section_model.json")
    args = parser.parse_args(argv)

    clusters = collect()
    model = build_model(clusters)
    gaps = find_gaps(model, clusters)
    if args.page:
        gaps = [g for g in gaps if g.code == args.page]

    total = sum(len(v) for v in clusters.values())
    covered = sum(len(e.copies) for e in model.values())
    print(f"sections           : {total} in {len(clusters)} clusters")
    print(f"canonical sections : {len(model)} (on >= {MIN_PAGES} pages), covering {covered} copies")
    print(f"gaps found         : {len(gaps)}")
    for kind, n in collections.Counter(g.kind for g in gaps).most_common():
        print(f"   {n:4}  {kind}")

    if args.model:
        print("\n=== derived common page model ===")
        for exp in sorted(model.values(), key=lambda e: (-e.pages, e.title)):
            wants = ",".join(
                w for w, on in (("table", exp.expects_table), ("list", exp.expects_list), ("img", exp.expects_image)) if on
            ) or "prose"
            print(f"  {exp.pages:3}/21  {exp.title[:44]:44} {exp.group.replace('group-',''):22} ~{exp.median_chars:5}ch  {wants}")

    print("\n=== highest-value gaps ===")
    for g in [g for g in gaps if g.kind != "optional-absent"][:25]:
        where = f"  [{g.manual}]" if g.manual else ""
        print(f"  {g.code} {g.kind:9} {g.title[:40]:40} {g.detail}{where}")

    by_page = collections.Counter(g.code for g in gaps if g.kind != "optional-absent")
    print("\n=== actionable gaps per page ===")
    for code, n in by_page.most_common():
        print(f"  {code}: {n}")

    if args.plan:
        PLAN_PATH.write_text(
            json.dumps(
                {
                    "model": [
                        {k: v for k, v in asdict(e).items() if k != "copies"}
                        for e in sorted(model.values(), key=lambda e: -e.pages)
                    ],
                    "gaps": [asdict(g) for g in gaps],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"\nwrote {PLAN_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
