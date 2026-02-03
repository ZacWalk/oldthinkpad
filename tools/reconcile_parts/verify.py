"""Verify per-page invariants for parts/*.html.

Run after migrate.py, or against the unmodified tree to get a baseline of
existing issues. Exits non-zero if any errors are found.

Invariants checked (per page):
  E1  All <article class="doc-section"> ids are unique.
  E2  Every TOC <a href="#x"> resolves to an article on the page.
  E3  Every TOC link text matches its target article's cleaned heading text.
  E4  No TOC id matches a known legacy/model-suffixed pattern.
  E5  Every intra-page <a href="#x"> in the body resolves to an article id.
"""
from __future__ import annotations
import argparse
import copy
import re
import sys
from pathlib import Path

from bs4 import BeautifulSoup

from .canonical import clean_heading_text

PARTS_DIR = Path("web/templates/parts")

LEGACY_ID_PATTERNS = [
    # Multi-model concatenations like -340x-345x, -701c-701cs (still bad).
    re.compile(r"-\d{3,4}[a-z]+-\d{3,4}[a-z]*$", re.IGNORECASE),
    # -thinkpad-... infix (replaced by neutral suffixes).
    re.compile(r"-thinkpad-", re.IGNORECASE),
    # Old aliases for canonical 'how-to-run-the-diagnostics' / 'locations'.
    re.compile(r"^running-(?:the-)?diagnostics$", re.IGNORECASE),
    re.compile(r"^how-to-run-(?:the-)?advanced-diagnostics$", re.IGNORECASE),
    re.compile(r"^how-to-run-diagnostics$", re.IGNORECASE),
    re.compile(r"^system-board-locations$", re.IGNORECASE),
    re.compile(r"^power-system-checkout$", re.IGNORECASE),
    # Multi-model concatenations spelled out (365c-cd-cs-csd-365e-and-ed etc.).
    re.compile(r"-365[a-z]+-(?:cd|cs|csd|ed)-", re.IGNORECASE),
]


def _split_raw_block(text: str) -> tuple[str, str, str]:
    pre, _, rest = text.partition("{% raw %}")
    inner, _, post = rest.partition("{% endraw %}")
    return pre, inner, post


def _heading_text(article) -> str:
    h = article.find("h3", class_="doc-section-title")
    if not h:
        return ""
    hcopy = copy.copy(h)
    for a in hcopy.find_all("a", class_="anchor-link"):
        a.extract()
    return clean_heading_text(hcopy.get_text(" ", strip=True))


def check_file(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    if "{% raw %}" not in text or "{% endraw %}" not in text:
        return [f"{path.name}: missing {{% raw %}} block"]
    _, inner, _ = _split_raw_block(text)
    soup = BeautifulSoup(inner, "html.parser")
    errors: list[str] = []

    articles = soup.find_all("article", class_="doc-section")
    article_ids: list[str] = []
    seen: set[str] = set()
    for art in articles:
        aid = art.get("id")
        if not aid:
            errors.append(f"{path.name}: E1 article without id")
            continue
        if aid in seen:
            errors.append(f"{path.name}: E1 duplicate article id #{aid}")
        seen.add(aid)
        article_ids.append(aid)
    id_to_heading = {aid: _heading_text(art) for aid, art in zip(article_ids, articles) if aid}

    nav = soup.find("nav", class_="mt-toc-nav")
    if nav is None:
        errors.append(f"{path.name}: no <nav class='mt-toc-nav'> found")
        return errors

    for a in nav.find_all("a"):
        href = a.get("href") or ""
        if not href.startswith("#"):
            errors.append(f"{path.name}: TOC entry has non-anchor href {href!r}")
            continue
        target = href[1:]
        if target not in seen:
            errors.append(f"{path.name}: E2 TOC href #{target} has no matching article")
            continue
        toc_text = clean_heading_text(a.get_text(" ", strip=True))
        head = id_to_heading.get(target, "")
        if head and toc_text != head:
            errors.append(
                f"{path.name}: E3 TOC text mismatch for #{target}: "
                f"toc={toc_text!r} heading={head!r}"
            )
        for pat in LEGACY_ID_PATTERNS:
            if pat.search(target):
                errors.append(f"{path.name}: E4 TOC id #{target} matches legacy pattern {pat.pattern!r}")
                break

    main = soup.find("main", class_="mt-doc")
    if main:
        for a in main.find_all("a"):
            href = a.get("href") or ""
            if not href.startswith("#"):
                continue
            target = href[1:]
            if target and target not in seen:
                errors.append(f"{path.name}: E5 body link #{target} has no matching article")

    return errors


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("files", nargs="*", help="restrict to specific file basenames")
    args = p.parse_args(argv)

    paths = sorted(PARTS_DIR.glob("*.html"))
    if args.files:
        wanted = set(args.files)
        paths = [p for p in paths if p.name in wanted]

    total_err = 0
    files_with_err = 0
    for path in paths:
        errs = check_file(path)
        if errs:
            files_with_err += 1
            total_err += len(errs)
            for e in errs:
                print(e)
    print(f"\nChecked {len(paths)} files; {files_with_err} with errors; {total_err} errors total.")
    return 1 if total_err else 0


if __name__ == "__main__":
    sys.exit(main())
