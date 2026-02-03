"""Canonical heading text, cleanup rules, and id rename rules.

The rewriter applies these in order:
  1. heading-text cleanup (regexes)
  2. global id renames (apply on every page)
  3. per-page id renames (curated for known model-suffixed ids)
  4. canonical heading text override (for ids in CANONICAL_HEADINGS)
  5. TOC link text is then synced to match the article heading
Section reordering, merging, and demotion are intentionally NOT done here -
those are content edits and need human review.
"""
from __future__ import annotations
import re

# --- 1. Heading-text cleanup ----------------------------------------------
# Applied to <h3 class="doc-section-title"> text and to TOC link text.
# Each entry is (compiled regex, replacement).
HEADING_CLEANUP_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # mojibake artefact "ù 1", "ù 2" etc. (numbered duplicate marker)
    (re.compile(r"\s*ù\s*\d+\s*$"), ""),
    # qualifiers in trailing parens we want to drop
    (re.compile(r"\s*\((?:XD|TP|XD\s*\d+|Multi-lingual\s+Translations)\)\s*$", re.IGNORECASE), ""),
    # collapse runs of whitespace
    (re.compile(r"\s{2,}"), " "),
    # trailing period on bare names like "Safety Notice 1."
    (re.compile(r"^(Safety Notice\s+\d+)\.\s*$"), r"\1"),
]


def clean_heading_text(text: str) -> str:
    out = text
    for rx, repl in HEADING_CLEANUP_PATTERNS:
        out = rx.sub(repl, out)
    return out.strip()


# --- 2. Global id renames (applied on every page) -------------------------
# These are id-form aliases that should always collapse to the canonical id,
# regardless of which page they appear on. A rename is only applied if the
# new id does not already exist on the page (clash detection in migrate.py).
GLOBAL_ID_RENAMES: dict[str, str] = {
    "system-board-locations": "locations",
    "power-system-checkout": "power-systems-checkout",
    "how-to-run-advanced-diagnostics": "how-to-run-the-diagnostics",
    "how-to-run-the-advanced-diagnostics": "how-to-run-the-diagnostics",
    "how-to-run-diagnostics": "how-to-run-the-diagnostics",
    "running-the-diagnostics": "how-to-run-the-diagnostics",
    "running-diagnostics": "how-to-run-the-diagnostics",
    "power-management-related-symptoms": "power-management-features",
    "undetermined-problem": "undetermined-problems",
}


# --- 3. Per-page id renames (model-suffixed ids on the curated TOC) -------
# Keys are filenames (basename). Values map old-id -> new-id. Renames that
# would clash with an existing id on the page are skipped with a warning
# (handled in migrate.py).
PER_PAGE_ID_RENAMES: dict[str, dict[str, str]] = {
    "2524.html": {
        "general-checkout-730te": "general-checkout",
        "symptom-to-fru-index-730te": "symptom-to-fru-index",
        "fru-codes-730te": "fru-codes",
    },
    "2610.html": {
        # product-overview-thinkpad-340x clashes with product-overview (intro);
        # leave it for manual review.
        "general-checkout-340x-345x": "general-checkout",
        "symptom-to-fru-index-thinkpad-340x-345x": "symptom-to-fru-index",
        "fru-removals-and-replacements-thinkpad-340x-345x": "fru-removals-and-replacements",
        "locations-thinkpad-340x-345x": "locations",
        "parts-listing-thinkpad-340x-345x": "parts-listing",
    },
    "2630.html": {
        # product-overview-701c-701cs clashes with product-overview (intro);
        # leave it for manual review.
        "checkout-guide-701c-701cs": "checkout-guide",
        "symptom-to-fru-index-701c-701cs": "symptom-to-fru-index",
        "numeric-error-codes-701c-701cs": "numeric-error-codes",
        "fru-removals-and-replacements-701c-701cs": "fru-removals-and-replacements",
        "locations-701c-701cs": "locations",
        "parts-listing-701c-701cs": "parts-listing",
    },
    "2625.html": {
        "parts-listing-365c-cd-cs-csd": "parts-listing",
    },
    "9546.html": {
        "parts-listing-760": "parts-listing",
    },
    "9552.html": {
        "thinkpad-700-parts-listing": "parts-listing",
    },
}


# --- 4. Canonical heading text -------------------------------------------
# After cleanup + renames, if an article id is in this map, force its heading
# text to the canonical form. The TOC link text is then synced from this.
CANONICAL_HEADINGS: dict[str, str] = {
    "product-overview": "Product Overview",
    "general-checkout": "General Checkout",
    "checkout-guide": "Checkout Guide",
    "how-to-run-the-diagnostics": "How to Run the Diagnostics",
    "symptom-to-fru-index": "Symptom-to-FRU Index",
    "numeric-error-codes": "Numeric Error Codes",
    "fru-codes": "FRU Codes",
    "beep-symptoms": "Beep Symptoms",
    "no-beep-symptoms": "No-Beep Symptoms",
    "intermittent-problems": "Intermittent Problems",
    "power-systems-checkout": "Power Systems Checkout",
    "power-management-features": "Power Management Features",
    "fru-removals-and-replacements": "FRU Removals and Replacements",
    "locations": "Locations",
    "parts-listing": "Parts Listing",
    "memory-checkout": "Memory Checkout",
    "status-indicators": "Status Indicators",
    "fn-key-combinations": "Fn Key Combinations",
    "screw-size-chart": "Screw Size Chart",
    "trackpoint-ii-checkout": "TrackPoint II Checkout",
    "miscellaneous-symptoms": "Miscellaneous Symptoms",
    "undetermined-problems": "Undetermined Problems",
    "power-on-password": "Power-On Password",
    "external-diskette-drive-checkout": "External Diskette Drive Checkout",
    "reset-button": "Reset Button",
}
