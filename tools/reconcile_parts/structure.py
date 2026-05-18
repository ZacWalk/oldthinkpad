"""Section inventory and restructuring plan for the parts templates.

Three structural problems, measured across the 21 templates:

  1. 831 of 1079 sections (77%) have no table-of-contents entry. The TOC holds
     exactly one link per group, so on 9546 a reader can reach 15 of 121
     sections and must scroll 390 KB for the rest.
  2. 802 sections (74%) sit in four "group-addl-*" catch-alls appended after
     the curated groups - including things a reader needs early, like
     "Power Systems Checkout" and "Checking the AC Adapter".
  3. Group order is near-canonical already, but pages disagree on which groups
     exist at all: 9548 has no checkout, diagnostics or symptom group.

This module reports the inventory and the proposed reclassification. It does
not rewrite anything - see `--plan` to emit the plan as JSON.

    python -m tools.reconcile_parts.structure                # summary
    python -m tools.reconcile_parts.structure --moves        # per-section moves
    python -m tools.reconcile_parts.structure --plan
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

PARTS_DIR = Path("web/templates/parts")
PLAN_PATH = Path("tools/structure_plan.json")

# Reader-first order: identify the machine, work out where to start, then the
# checks a fault actually leads to, then reference material, then legal text.
CANONICAL_ORDER = [
    "group-overview",
    "group-triage",
    "group-checkout",
    "group-power",
    "group-diagnostics",
    "group-symptom_to_fru",
    "group-error_codes",
    "group-beep_symptoms",
    "group-fru_codes",
    "group-intermittent",
    "group-removal_replacement",
    "group-locations",
    "group-setup_config",
    "group-parts_catalog",
    "group-reference",
    "group-safety",
]

GROUP_LABELS = {
    "group-overview": "Overview",
    "group-triage": "Start Here",
    "group-checkout": "Checkout Procedures",
    "group-power": "Power &amp; Batteries",
    "group-diagnostics": "Diagnostics",
    "group-symptom_to_fru": "Symptom to FRU",
    "group-error_codes": "Error Codes",
    "group-beep_symptoms": "Beep Symptoms",
    "group-fru_codes": "FRU Codes",
    "group-intermittent": "Intermittent Problems",
    "group-removal_replacement": "Removals &amp; Replacements",
    "group-locations": "Locations &amp; Diagrams",
    "group-setup_config": "Setup, BIOS &amp; Passwords",
    "group-parts_catalog": "Parts Catalog",
    "group-reference": "Additional Reference",
    "group-safety": "Safety Notices",
}

# Ordered most-specific first; the first match wins.
CLASSIFIERS: list[tuple[str, re.Pattern[str]]] = [
    # IBM numbers every removal procedure, e.g. "1060 Top Cover".
    ("group-removal_replacement", re.compile(r"^\d{4}\b")),
    ("group-removal_replacement", re.compile(r"screw size|removals?( models)?|replacements?|replacing|related service procedures|fru service procedures", re.I)),
    ("group-safety", re.compile(r"safety|laser compliance", re.I)),
    ("group-triage", re.compile(r"what to do first|read this first|checkout guide|general checkout|how to use error|how to diagnose", re.I)),
    ("group-setup_config", re.compile(r"password|setup|bios|flash memory|eeprom|utilit|configuration preload|suspend and resume|preload|restoring the|installing a new version", re.I)),
    ("group-power", re.compile(r"battery|ac adapter|power system|power-related|power related|charging|quick charger|car[- ]battery|power management|power overload", re.I)),
    ("group-beep_symptoms", re.compile(r"beep", re.I)),
    ("group-error_codes", re.compile(r"error code|error message|numeric error|post error", re.I)),
    ("group-fru_codes", re.compile(r"fru code", re.I)),
    ("group-intermittent", re.compile(r"intermittent", re.I)),
    ("group-symptom_to_fru", re.compile(r"symptom|undetermined problem|troubleshooting|error log|failed device|problems?$", re.I)),
    ("group-diagnostics", re.compile(r"diagnostic|pc[- ]doctor|pqa|low[- ]level format|self[- ]test|module testing|stopping the tests", re.I)),
    ("group-checkout", re.compile(r"checkout|\btest\b|checking |installed devices", re.I)),
    ("group-locations", re.compile(r"locations?|\b(top|bottom|rear|front|interior) view\b|view\)|system board|connector|pushbutton|reset button|\bcard\b", re.I)),
    ("group-parts_catalog", re.compile(r"parts list|parts catalog|part list|fru p/?n|common parts|option fru", re.I)),
    ("group-overview", re.compile(r"overview|introduction|product |specifications|features|status indicator|fn key|function key|key combinations", re.I)),
]

# Where a section goes when no rule matches. Mis-filing a wiring diagram as
# "Symptom to FRU" is worse than admitting it is reference material.
FALLBACK_BY_SOURCE = {
    "group-addl-mechanical-and-diagrams": "group-locations",
    "group-addl-symptoms-and-troubleshooting": "group-symptom_to_fru",
    "group-addl-power-and-battery": "group-power",
    "group-addl-peripherals-and-add-ons": "group-reference",
}


@dataclass
class Section:
    code: str
    section_id: str
    title: str
    current_group: str
    target_group: str
    in_toc: bool

    @property
    def moved(self) -> bool:
        return self.current_group != self.target_group


def classify(title: str, current_group: str) -> str:
    for group, pattern in CLASSIFIERS:
        if pattern.search(title):
            return group
    if current_group in FALLBACK_BY_SOURCE:
        return FALLBACK_BY_SOURCE[current_group]
    return current_group if current_group in CANONICAL_ORDER else "group-reference"


def _heading(article) -> str:
    heading = article.find("h3", class_="doc-section-title")
    if not heading:
        return ""
    copy = BeautifulSoup(str(heading), "html.parser")
    for anchor in copy.find_all("a", class_="anchor-link"):
        anchor.extract()
    return clean_heading_text(" ".join(copy.get_text(" ", strip=True).split()))


def inventory() -> list[Section]:
    out: list[Section] = []
    for path in sorted(PARTS_DIR.glob("*.html")):
        inner = path.read_text(encoding="utf-8").partition("{% raw %}")[2].partition("{% endraw %}")[0]
        soup = BeautifulSoup(inner, "html.parser")
        nav = soup.find("nav", class_="mt-toc-nav")
        toc = {a.get("href", "")[1:] for a in nav.find_all("a")} if nav else set()

        for article in soup.find_all("article", class_="doc-section"):
            section_id = article.get("id")
            if not section_id:
                continue
            parent = article.find_parent("section", class_="doc-group")
            current = parent.get("id", "(none)") if parent else "(none)"
            title = _heading(article)
            out.append(
                Section(path.stem, section_id, title, current, classify(title, current), section_id in toc)
            )
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--moves", action="store_true", help="list every section that changes group")
    parser.add_argument("--checkouts", action="store_true", help="show the checkout hierarchy per machine")
    parser.add_argument("--plan", action="store_true", help="write the plan to tools/structure_plan.json")
    args = parser.parse_args(argv)

    sections = inventory()
    moved = [s for s in sections if s.moved]
    hidden = [s for s in sections if not s.in_toc]

    print(f"sections            : {len(sections)} across {len(set(s.code for s in sections))} pages")
    print(f"missing from TOC    : {len(hidden)} ({len(hidden) / len(sections):.0%})")
    print(f"reclassified        : {len(moved)} ({len(moved) / len(sections):.0%})")

    print("\n=== proposed group sizes (canonical order) ===")
    after = collections.Counter(s.target_group for s in sections)
    before = collections.Counter(s.current_group for s in sections)
    for group in CANONICAL_ORDER:
        print(f"  {group:32} {before.get(group, 0):4} -> {after.get(group, 0):4}")
    leftover = {g: n for g, n in after.items() if g not in CANONICAL_ORDER}
    if leftover:
        print("  unplaced:", leftover)

    print("\n=== biggest flows ===")
    flows = collections.Counter((s.current_group, s.target_group) for s in moved)
    for (src, dst), n in flows.most_common(12):
        print(f"  {n:4}  {src:40} -> {dst}")

    if args.moves:
        print("\n=== per-section moves ===")
        for s in moved:
            print(f"  {s.code} #{s.section_id:44} {s.current_group:34} -> {s.target_group}")

    if args.checkouts:
        print("\n=== checkout hierarchy per machine ===")
        by_code: dict[str, list[Section]] = collections.defaultdict(list)
        for s in sections:
            by_code[s.code].append(s)
        for code in sorted(by_code):
            entry = [s for s in by_code[code] if s.target_group == "group-triage"]
            checks = [s for s in by_code[code] if s.target_group == "group-checkout"]
            power = [s for s in by_code[code] if s.target_group == "group-power"]
            flag = "" if entry else "   <-- NO ENTRY POINT"
            print(f"  {code}: entry={len(entry)} checkout={len(checks)} power={len(power)}{flag}")
            for s in entry:
                print(f"        start: {s.title}")

    if args.plan:
        PLAN_PATH.write_text(json.dumps([asdict(s) for s in sections], indent=2), encoding="utf-8")
        print(f"\nwrote {PLAN_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
