"""Phase B: cross-page redundancy analysis of the parts templates.

821 of 1079 sections are re-emissions of the same IBM KB articles ("Safety
Notice" appears on 46 pages), so the hope was that a majority vote across
copies would correct OCR damage.

It does not. Run over the corpus, every *substantive* divergence turns out to
involve digits, and those are real machine differences (4MB vs 8MB of memory,
+7.2V vs +8.0V battery packs) rather than scanning errors. The remainder is
punctuation noise. So this module deliberately does not rewrite anything.

What it is good for is triage: the digit divergences are precisely the facts
worth checking against the manuals, and corroborate.py consumes them.

    python -m tools.reconcile_parts.consensus
    python -m tools.reconcile_parts.consensus --json
"""
from __future__ import annotations

import argparse
import collections
from dataclasses import dataclass, asdict
import difflib
import json
from pathlib import Path
import re

from bs4 import BeautifulSoup

from .canonical import clean_heading_text
from .textnorm import fold, normalise

PARTS_DIR = Path("web/templates/parts")

# Leaf elements whose text is compared across pages.
TEXT_TAGS = ("p", "li", "td", "th", "dt", "dd")

# Tokens that make a difference machine-specific rather than an OCR artefact.
MODEL_TOKEN_RE = re.compile(r"\d|\b[A-Z]{2,}\b")

# A unit must be at least this long to be worth comparing.
MIN_UNIT_WORDS = 4


def _alnum(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


@dataclass
class Candidate:
    file: str
    section_id: str
    title: str
    minority: str
    majority: str
    support: int
    total: int
    changes: list[str]
    verdict: str
    reason: str


def _split_raw(text: str) -> str:
    return text.partition("{% raw %}")[2].partition("{% endraw %}")[0]


def _section_title(article) -> str:
    heading = article.find("h3", class_="doc-section-title")
    if not heading:
        return ""
    copy = BeautifulSoup(str(heading), "html.parser")
    for anchor in copy.find_all("a", class_="anchor-link"):
        anchor.extract()
    return clean_heading_text(" ".join(copy.get_text(" ", strip=True).split()))


def _title_key(title: str) -> str:
    """Group key that ignores model suffixes, e.g. 'General Checkout (730TE)'."""
    return re.sub(r"\d+", "", fold(title)).strip()


def _unit_key(text: str) -> str:
    """Cluster key: identical wording ignoring digits, so variants collide."""
    return re.sub(r"\d+", "#", fold(text))


def collect_units(paths: list[Path]) -> dict[str, list[dict]]:
    """Map (title_key, unit_key) -> list of occurrences across all pages."""
    buckets: dict[str, list[dict]] = collections.defaultdict(list)
    for path in paths:
        soup = BeautifulSoup(_split_raw(path.read_text(encoding="utf-8")), "html.parser")
        for article in soup.find_all("article", class_="doc-section"):
            title = _section_title(article)
            tkey = _title_key(title)
            for el in article.find_all(TEXT_TAGS):
                if el.find(TEXT_TAGS):  # only leaf-level text blocks
                    continue
                text = normalise(el.get_text(" ", strip=True))
                if len(text.split()) < MIN_UNIT_WORDS:
                    continue
                buckets[f"{tkey}\u0000{_unit_key(text)}"].append(
                    {
                        "file": path.name,
                        "section_id": article.get("id") or "",
                        "title": title,
                        "text": text,
                    }
                )
    return buckets


def _describe_changes(minority: str, majority: str) -> list[str]:
    matcher = difflib.SequenceMatcher(None, minority.split(), majority.split())
    changes = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        before = " ".join(minority.split()[i1:i2]) or "(nothing)"
        after = " ".join(majority.split()[j1:j2]) or "(nothing)"
        changes.append(f"{before!r} -> {after!r}")
    return changes


def find_candidates(buckets: dict[str, list[dict]]) -> list[Candidate]:
    candidates: list[Candidate] = []
    for occurrences in buckets.values():
        if len(occurrences) < 3:
            continue
        forms = collections.Counter(o["text"] for o in occurrences)
        if len(forms) < 2:
            continue
        majority, support = forms.most_common(1)[0]
        # Require a real majority, not a plurality of noise.
        if support < 2 or support <= len(occurrences) / 2:
            continue
        for occurrence in occurrences:
            text = occurrence["text"]
            if text == majority:
                continue
            changes = _describe_changes(text, majority)
            if _alnum(text) == _alnum(majority):
                verdict, reason = "cosmetic", "differs only in punctuation, spacing or case"
            elif any(MODEL_TOKEN_RE.search(c) for c in changes):
                verdict, reason = "review", "changed span has digits or an acronym - may be machine-specific"
            else:
                verdict, reason = "auto", f"{support}/{len(occurrences)} copies agree on the majority form"
            candidates.append(
                Candidate(
                    file=occurrence["file"],
                    section_id=occurrence["section_id"],
                    title=occurrence["title"],
                    minority=text,
                    majority=majority,
                    support=support,
                    total=len(occurrences),
                    changes=changes,
                    verdict=verdict,
                    reason=reason,
                )
            )
    return candidates


def contested_facts(paths: list[Path]) -> list[Candidate]:
    """Divergences worth verifying against the manuals (Phase C input)."""
    return [c for c in find_candidates(collect_units(paths)) if c.verdict == "review"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="*", help="restrict to specific template basenames")
    parser.add_argument("--json", action="store_true", help="emit findings as JSON")
    args = parser.parse_args(argv)

    paths = sorted(PARTS_DIR.glob("*.html"))
    if args.files:
        wanted = set(args.files)
        paths = [p for p in paths if p.name in wanted]

    buckets = collect_units(paths)
    candidates = find_candidates(buckets)
    auto = [c for c in candidates if c.verdict == "auto"]
    review = [c for c in candidates if c.verdict == "review"]
    cosmetic = [c for c in candidates if c.verdict == "cosmetic"]

    if args.json:
        print(json.dumps([asdict(c) for c in candidates], indent=2, ensure_ascii=False))
        return 0

    shared = sum(1 for v in buckets.values() if len(v) > 1)
    print(f"comparable text units : {len(buckets)} ({shared} shared across pages)")
    print(
        f"divergences found     : {len(candidates)}  "
        f"(auto {len(auto)} / review {len(review)} / cosmetic {len(cosmetic)})"
    )

    for c in auto:
        print(f"\n[auto]   {c.file} #{c.section_id}  ({c.support}/{c.total} agree)")
        for change in c.changes[:4]:
            print(f"         {change}")
    for c in review[:20]:
        print(f"\n[review] {c.file} #{c.section_id}  ({c.support}/{c.total} agree)")
        for change in c.changes[:4]:
            print(f"         {change}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
