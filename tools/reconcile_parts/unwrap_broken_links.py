"""Unwrap broken intra-page anchors (`<a href="#missing">…</a>` -> `…`).

For each parts template, find every href="#X" and, if no element on the page has
id="X", replace just the <a ...>...</a> wrapper with its inner text content
(preserving inner markup like <strong>).

Idempotent and safe: only touches anchors whose target doesn't exist on the
same page. Whitespace and surrounding markup are preserved.

Usage:
  python -m tools.reconcile_parts.unwrap_broken_links              # all parts pages
  python -m tools.reconcile_parts.unwrap_broken_links 9545.html    # one file
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

PARTS_DIR = Path("web/templates/parts")

ID_RE = re.compile(r'\bid="([^"]+)"')
# Non-greedy anchor; allow nested markup but stop at first </a>.
ANCHOR_RE = re.compile(
    r'<a\s+href="#([^"]+)"\s*>(.*?)</a>',
    re.DOTALL,
)


def unwrap_in_text(text: str) -> tuple[str, int]:
    ids = set(ID_RE.findall(text))
    removed = 0

    def repl(m: re.Match[str]) -> str:
        nonlocal removed
        target = m.group(1)
        if target in ids:
            return m.group(0)
        removed += 1
        return m.group(2)

    return ANCHOR_RE.sub(repl, text), removed


def process(path: Path) -> int:
    text = path.read_text(encoding="utf-8")
    new_text, removed = unwrap_in_text(text)
    if removed and new_text != text:
        path.write_text(new_text, encoding="utf-8")
        print(f"{path.name}: unwrapped {removed} broken anchor(s)")
    else:
        print(f"{path.name}: no broken anchors")
    return removed


def main(argv: list[str]) -> int:
    if argv:
        targets = [PARTS_DIR / name for name in argv]
    else:
        targets = sorted(PARTS_DIR.glob("*.html"))
    total = 0
    for p in targets:
        total += process(p)
    print(f"total unwrapped: {total}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
