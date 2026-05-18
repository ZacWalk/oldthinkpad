"""Shared text normalisation and entity extraction used by the corroboration tools.

The parts HTML and the PDF text layers come from different sources (an IBM
support KB export vs. scanned/native manual PDFs), so nothing matches unless
both sides are pushed through the same normalisation first.
"""
from __future__ import annotations

import re
import unicodedata

# Ligatures and OCR lookalikes that appear in the PDF text layers.
_CHAR_FIXES = {
    "\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl",
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    "\u2013": "-", "\u2014": "-", "\u2212": "-", "\u00ad": "",
    "\u00a0": " ", "\u2007": " ", "\u202f": " ", "\ufeff": "",
    # IBM's manual font maps its bullet glyph to 0x9f; without this, every
    # bulleted line in the manuals indexes as an unprintable control character.
    "\x9f": "\u2022",
}

# Anything else in the C0/C1 control ranges is font-encoding noise, not text.
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9e\xa0]")

_WS = re.compile(r"\s+")

# IBM FRU / part numbers: 7-8 digits, sometimes with a letter suffix.
FRU_RE = re.compile(r"\b(\d{7,8}[A-Z]?)\b")
# POST / numeric error codes as written in the maintenance manuals.
ERROR_CODE_RE = re.compile(r"\b(I9990\d{3}|\d{3}-\d{3}|0[1-9]\d{2})\b")
# Machine-type codes used by this site.
MT_RE = re.compile(r"\b(2523|2524|2603|2604|2609|2610|2615|2619|2620|2625|2626|2630|2635|2640|8543|8551|8554|9545|9546|9548|9552)\b")


def normalise(text: str) -> str:
    """Collapse unicode quirks and whitespace so two sources can be compared."""
    text = unicodedata.normalize("NFKC", text)
    for bad, good in _CHAR_FIXES.items():
        text = text.replace(bad, good)
    text = _CONTROL.sub(" ", text)
    return _WS.sub(" ", text).strip()


def fold(text: str) -> str:
    """Aggressive fold for fuzzy matching: lowercase, alphanumerics only."""
    return re.sub(r"[^a-z0-9]+", " ", normalise(text).lower()).strip()


def shingles(text: str, n: int = 5) -> set[str]:
    """Word n-grams for cheap similarity scoring."""
    words = fold(text).split()
    if len(words) < n:
        return {" ".join(words)} if words else set()
    return {" ".join(words[i : i + n]) for i in range(len(words) - n + 1)}


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def containment(needle: set[str], haystack: set[str]) -> float:
    """Fraction of `needle` present in `haystack`.

    Jaccard is the wrong measure when comparing a sentence to a whole page:
    the union is dominated by the page, so even a perfect quote scores near
    zero. Containment is size-asymmetric and does the right thing.
    """
    if not needle:
        return 0.0
    return len(needle & haystack) / len(needle)


def digit_variants(token: str) -> set[str]:
    """OCR-confusable variants of a numeric token (edit distance 1, same length)."""
    confusions = {
        "0": "O8D", "1": "Il7", "2": "Z", "3": "8B", "4": "A",
        "5": "S6", "6": "5G", "7": "1T", "8": "0B3", "9": "gq",
        "O": "0", "I": "1", "S": "5", "B": "8", "Z": "2",
    }
    out: set[str] = set()
    for i, ch in enumerate(token):
        for repl in confusions.get(ch.upper(), ""):
            out.add(token[:i] + repl + token[i + 1 :])
    return out
