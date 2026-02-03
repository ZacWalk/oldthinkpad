"""One-off cleanup of OCR/transcription artifacts in web/templates/parts/*.html.

Run from anywhere: `python tools/fix_parts_ocr.py` (no deps).
Idempotent — safe to re-run.
"""
from __future__ import annotations

import re
from pathlib import Path

PARTS_DIR = Path(__file__).resolve().parent.parent / "web" / "templates" / "parts"


# (pattern, replacement, is_regex, description)
RULES: list[tuple[str, str, bool, str]] = [
    # Flow-chart connector cruft from PDF OCR. Always followed by whitespace + content.
    (r"\+-\+-\+\s*", "", True, "remove +-+-+ flow-chart cruft"),
    # Leading pipe + whitespace inside <li> from broken table/flow OCR.
    (r"<li>\|\s+", "<li>", True, "strip leading | inside <li>"),
    # Same pattern but inside <td> (seen in 9552.html).
    (r"<td>\|\s+", "<td>", True, "strip leading | inside <td>"),
    # OCR'd '****' bold/emphasis marker leakage (Markdown-like cruft in HTML).
    (r"\*{4,}", "", True, "remove **** OCR cruft"),
    # Common typos.
    (r"\bproblen\b", "problem", True, "spelling: problen -> problem"),
    (r"\bappropreate\b", "appropriate", True, "spelling: appropreate -> appropriate"),
    (r"\boccured\b", "occurred", True, "spelling: occured -> occurred"),
    # Duplicated-word typos.
    (r"\bthe the\b", "the", True, "duplicate word: the the"),
    # Specific 4x repetition seen in 2625.html after problen normalisation.
    (
        r"(If you suspect a problem, go to step\s+){2,}",
        "If you suspect a problem, go to step ",
        True,
        "collapse 4x duplicated 'If you suspect a problem' phrase",
    ),
    # 9546.html: `<strong>Do</strong>not` -> `<strong>Do not</strong>`
    (
        "<strong>Do</strong>not replace a nondefective FRU.",
        "<strong>Do not</strong> replace a nondefective FRU.",
        False,
        "9546: fix 'Do not' bold split",
    ),
]

# Per-file pinpoint deletions (exact-string match, removed entirely incl. line break).
LINE_DELETIONS: dict[str, list[str]] = {
    "9546.html": [
        # Two stray truncated bullets right after the 760E section header.
        "              <li>Model 760E &lt;</li>\n",
    ],
}


def apply_rules(text: str) -> tuple[str, list[str]]:
    notes: list[str] = []
    for pat, repl, is_re, desc in RULES:
        if is_re:
            new, n = re.subn(pat, repl, text)
        else:
            n = text.count(pat)
            new = text.replace(pat, repl)
        if n:
            notes.append(f"  {desc}: {n}")
            text = new
    return text, notes


def apply_deletions(name: str, text: str) -> tuple[str, list[str]]:
    notes: list[str] = []
    for snippet in LINE_DELETIONS.get(name, []):
        n = text.count(snippet)
        if n:
            text = text.replace(snippet, "")
            notes.append(f"  delete line ({n}x): {snippet.strip()[:60]}")
    return text, notes


def main() -> None:
    files = sorted(PARTS_DIR.glob("*.html"))
    total_changed = 0
    for f in files:
        original = f.read_text(encoding="utf-8")
        text, notes = apply_rules(original)
        text, dnotes = apply_deletions(f.name, text)
        notes.extend(dnotes)
        if text != original:
            f.write_text(text, encoding="utf-8")
            total_changed += 1
            print(f"{f.name}:")
            for n in notes:
                print(n)
    print(f"\nUpdated {total_changed} file(s).")


if __name__ == "__main__":
    main()
