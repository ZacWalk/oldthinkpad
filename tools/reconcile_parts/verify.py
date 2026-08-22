"""Verify per-page invariants for parts/*.html.

Run after migrate.py, or against the unmodified tree to get a baseline of
existing issues. Exits non-zero if any errors are found.

Invariants checked (per page):
  E1  All <article class="doc-section"> ids are unique.
  E2  Every TOC <a href="#x"> resolves to an article on the page.
  E3  Every TOC link text matches its target article's cleaned heading text.
  E4  No TOC id matches a known legacy/model-suffixed pattern.
  E5  Every intra-page <a href="#x"> in the body resolves to an existing id.
    E6  The template does not nest a second <main> inside base.html's <main>.
    E7  Block content is not nested inside a callout paragraph.
    E8  The browser-title block contains text only.
    E9  The displayed section count matches the extracted article count.
    E10 Lists are nested inside list items, never directly inside another list.
    E11 All element ids are unique, including document-group wrappers.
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


def _line_number(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _template_checks(path: Path, text: str, article_count: int) -> list[str]:
    errors: list[str] = []

    main_match = re.search(r"<main\b[^>]*\bclass=[\"'][^\"']*\bmt-doc\b", text, re.IGNORECASE)
    if main_match:
        errors.append(
            f"{path.name}:{_line_number(text, main_match.start())}: "
            "E6 nested <main class='mt-doc'>; base.html already provides <main>"
        )

    callout_pattern = re.compile(
        r"<p\b[^>]*\bclass=[\"'][^\"']*\bcallout\b[^\"']*[\"'][^>]*>"
        r"(?:(?!</p>).)*<(?:ul|ol|div|table)\b",
        re.IGNORECASE | re.DOTALL,
    )
    for match in callout_pattern.finditer(text):
        errors.append(
            f"{path.name}:{_line_number(text, match.start())}: "
            "E7 block content nested inside <p class='callout'>"
        )

    title_match = re.search(r"{%\s*block\s+title\s*%}(.*?){%\s*endblock\s*%}", text, re.DOTALL)
    if title_match and re.search(r"<[^>]+>", title_match.group(1)):
        errors.append(
            f"{path.name}:{_line_number(text, title_match.start(1))}: "
            "E8 HTML markup in browser-title block"
        )

    header_match = re.search(
        r"<header\b[^>]*\bclass=[\"'][^\"']*\bmt-header\b[^\"']*[\"'][^>]*>(.*?)</header>",
        text,
        re.IGNORECASE | re.DOTALL,
    )
    count_match = (
        re.search(r"(\d+)(?:\s*</strong>)?\s+sections?\b", header_match.group(1))
        if header_match
        else None
    )
    if count_match and int(count_match.group(1)) != article_count:
        errors.append(
            f"{path.name}:{_line_number(text, count_match.start())}: E9 displayed section count "
            f"{count_match.group(1)} does not match {article_count} extracted articles"
        )

    return errors


def heading_outline(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    soup = BeautifulSoup(text, "html.parser")
    outline: list[str] = []
    for heading in soup.find_all(re.compile(r"^h[1-6]$")):
        outline.append(f"H{heading.name[1]} {clean_heading_text(heading.get_text(' ', strip=True))}")
    return outline


def _slug(text: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", text.lower())).strip("-")


def _is_honest_slug(section_id: str, heading: str) -> bool:
    """True when the id is derived from the heading (possibly shortened).

    E4 exists to catch ids left behind by renames, e.g. `general-checkout-340x-345x`
    pointing at a section now titled "General Checkout". An id like
    `removals-models-355x-360x` whose heading really is "Removals Models 355x,
    360x" is not legacy - the model numbers are part of the section's name, and
    a truncated slug such as `model-760e-9546` is still honestly derived.
    """
    if not heading:
        return False
    slug = _slug(heading)
    base = re.sub(r"-\d+$", "", section_id)
    for candidate in (section_id, base):
        if candidate == slug or slug.startswith(candidate + "-"):
            return True
    return False


def check_file(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    if "{% raw %}" not in text or "{% endraw %}" not in text:
        return [f"{path.name}: missing {{% raw %}} block"]
    _, inner, _ = _split_raw_block(text)
    soup = BeautifulSoup(inner, "html.parser")
    errors = _template_checks(path, text, len(soup.find_all("article", class_="doc-section")))

    all_ids: set[str] = set()
    duplicate_ids: set[str] = set()
    for element in soup.find_all(id=True):
        element_id = str(element["id"])
        if element_id in all_ids and element_id not in duplicate_ids:
            errors.append(f"{path.name}: E11 duplicate element id #{element_id}")
            duplicate_ids.add(element_id)
        all_ids.add(element_id)

    for parent in soup.find_all(["ul", "ol"]):
        for nested in parent.find_all(["ul", "ol"], recursive=False):
            errors.append(
                f"{path.name}: E10 <{nested.name}> nested directly inside "
                f"<{parent.name}>; wrap it in the preceding <li>"
            )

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
            if pat.search(target) and not _is_honest_slug(target, head):
                errors.append(f"{path.name}: E4 TOC id #{target} matches legacy pattern {pat.pattern!r}")
                break

    main = soup.find(class_="mt-doc")
    if main:
        for a in main.find_all("a"):
            href = a.get("href") or ""
            if not href.startswith("#"):
                continue
            target = href[1:]
            if target and target not in all_ids:
                errors.append(f"{path.name}: E5 body link #{target} has no matching element")

    return errors


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("files", nargs="*", help="restrict to specific file basenames")
    p.add_argument(
        "--outline",
        action="store_true",
        help="print each page's heading hierarchy before validation results",
    )
    args = p.parse_args(argv)

    paths = sorted(PARTS_DIR.glob("*.html"))
    if args.files:
        wanted = set(args.files)
        paths = [p for p in paths if p.name in wanted]

    total_err = 0
    files_with_err = 0
    for path in paths:
        if args.outline:
            print(f"\n{path}:")
            for heading in heading_outline(path):
                print(f"  {heading}")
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
