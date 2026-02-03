"""Rewrite parts/*.html using targeted string edits (preserves whitespace).

Strategy:
  1. Parse the raw block with bs4 in read-only mode to discover:
       - which article ids exist
       - current heading text per article
  2. Build a rename map (global + per-page) with clash detection.
  3. Apply the changes as targeted string substitutions on the raw block
     so all unrelated formatting and attribute order are preserved.

Conservative scope (what this DOES not do):
  - section reordering, merging, demoting <h2> to <h3>
  - adding TOC entries for articles not currently in the TOC
  - repairing pre-existing dangling intra-page links
"""
from __future__ import annotations

import argparse
import copy
import difflib
import re
import sys
from pathlib import Path

from bs4 import BeautifulSoup

from .canonical import (
    CANONICAL_HEADINGS,
    GLOBAL_ID_RENAMES,
    PER_PAGE_ID_RENAMES,
    clean_heading_text,
)
from .verify import check_file as verify_file

PARTS_DIR = Path("web/templates/parts")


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


def build_rename_map(
    page_name: str, current_ids: set[str]
) -> tuple[dict[str, str], list[str]]:
    warnings: list[str] = []
    proposed: dict[str, str] = {}
    proposed.update(GLOBAL_ID_RENAMES)
    proposed.update(PER_PAGE_ID_RENAMES.get(page_name, {}))
    applicable = {old: new for old, new in proposed.items() if old in current_ids}

    final: dict[str, str] = {}
    seen_targets: dict[str, str] = {}
    for old, new in applicable.items():
        if new == old:
            continue
        if new in current_ids and new not in applicable:
            warnings.append(
                f"{page_name}: skip rename #{old} -> #{new} (target id already on page)"
            )
            continue
        if new in seen_targets:
            warnings.append(
                f"{page_name}: skip rename #{old} -> #{new} "
                f"(already renaming #{seen_targets[new]} -> #{new})"
            )
            continue
        seen_targets[new] = old
        final[old] = new
    return final, warnings


def _h3_inner_pattern(article_id: str) -> re.Pattern[str]:
    """Match an h3 by following anchor href (the h3 has no id of its own)."""
    return re.compile(
        r'(<h3 class="doc-section-title">\s*)'
        r'([^<]*?)'
        r'(\s*<a class="anchor-link"\s+href="#' + re.escape(article_id) + r'")',
        re.DOTALL,
    )


def _aria_label_pattern(article_id: str) -> re.Pattern[str]:
    return re.compile(
        r'(<a class="anchor-link"\s+href="#'
        + re.escape(article_id)
        + r'"\s+aria-label=")[^"]*(")',
    )


_NAV_BLOCK_RE = re.compile(
    r'(<nav class="mt-toc-nav"[^>]*>)(.*?)(</nav>)',
    re.DOTALL,
)


def _toc_link_pattern(target_id: str) -> re.Pattern[str]:
    return re.compile(
        r'(<a href="#' + re.escape(target_id) + r'">)([^<]*)(</a>)',
    )


def rewrite_inner(page_name: str, inner: str) -> tuple[str, list[str]]:
    soup = BeautifulSoup(inner, "html.parser")
    articles = soup.find_all("article", class_="doc-section")
    current_ids = {a.get("id") for a in articles if a.get("id")}
    rename_map, warnings = build_rename_map(page_name, current_ids)

    pre_headings_by_old: dict[str, str] = {}
    for art in articles:
        aid = art.get("id")
        if aid:
            pre_headings_by_old[aid] = _heading_text(art)

    new_inner = inner

    # 1. Apply id renames as literal substitutions.
    for old, new in rename_map.items():
        new_inner = new_inner.replace(f'id="{old}"', f'id="{new}"')
        new_inner = new_inner.replace(f'href="#{old}"', f'href="#{new}"')

    # Build the post-rename id -> canonical heading map.
    final_id_to_heading: dict[str, str] = {}
    for old_id, current_heading in pre_headings_by_old.items():
        new_id = rename_map.get(old_id, old_id)
        canonical = CANONICAL_HEADINGS.get(new_id, current_heading)
        final_id_to_heading[new_id] = canonical

    # 2. Update <h3> heading text and aria-labels per article.
    for new_id, desired_heading in final_id_to_heading.items():
        old_id = next((o for o, n in rename_map.items() if n == new_id), new_id)
        current_heading = pre_headings_by_old.get(old_id, "")
        if desired_heading == current_heading:
            continue

        h3_pat = _h3_inner_pattern(new_id)
        m = h3_pat.search(new_inner)
        if m is None:
            warnings.append(
                f"{page_name}: could not locate <h3> for #{new_id} "
                f"(want {current_heading!r} -> {desired_heading!r})"
            )
        else:
            new_inner = (
                new_inner[: m.start(2)]
                + desired_heading
                + new_inner[m.end(2):]
            )

        aria_pat = _aria_label_pattern(new_id)
        new_inner = aria_pat.sub(
            lambda mm, t=desired_heading: f"{mm.group(1)}Permalink to {t}{mm.group(2)}",
            new_inner,
        )

    # 3. Sync TOC link text inside the <nav class="mt-toc-nav"> block.
    def _patch_nav(m: re.Match[str]) -> str:
        head, body, tail = m.group(1), m.group(2), m.group(3)
        for tgt_id, desired in final_id_to_heading.items():
            link_pat = _toc_link_pattern(tgt_id)
            body = link_pat.sub(
                lambda mm, t=desired: f"{mm.group(1)}{t}{mm.group(3)}",
                body,
            )
        return head + body + tail

    new_inner = _NAV_BLOCK_RE.sub(_patch_nav, new_inner, count=1)

    return new_inner, warnings


def rewrite_file(path: Path) -> tuple[str, list[str]]:
    text = path.read_text(encoding="utf-8")
    if "{% raw %}" not in text or "{% endraw %}" not in text:
        return text, [f"{path.name}: no raw block, skipped"]
    pre, inner, post = _split_raw_block(text)
    new_inner, warnings = rewrite_inner(path.name, inner)
    if new_inner == inner:
        return text, warnings
    return pre + "{% raw %}" + new_inner + "{% endraw %}" + post, warnings


def diff(a: str, b: str, name: str) -> str:
    return "".join(
        difflib.unified_diff(
            a.splitlines(keepends=True),
            b.splitlines(keepends=True),
            fromfile=f"a/{name}",
            tofile=f"b/{name}",
            n=2,
        )
    )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="dry run, print diffs")
    mode.add_argument("--write", action="store_true", help="apply changes")
    p.add_argument("files", nargs="*", help="restrict to specific filename basenames")
    args = p.parse_args(argv)

    paths = sorted(PARTS_DIR.glob("*.html"))
    if args.files:
        wanted = set(args.files)
        paths = [p for p in paths if p.name in wanted]

    changed = 0
    failed = 0
    for path in paths:
        original = path.read_text(encoding="utf-8")
        try:
            new_text, warnings = rewrite_file(path)
        except Exception as e:  # noqa: BLE001
            print(f"!! {path.name}: {type(e).__name__}: {e}", file=sys.stderr)
            failed += 1
            continue
        for w in warnings:
            print(f"   warn: {w}")
        if new_text == original:
            continue
        changed += 1
        if args.check:
            print(diff(original, new_text, path.name))
        else:
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text(new_text, encoding="utf-8")
            errs = verify_file(tmp)
            base_errs = verify_file(path)
            if len(errs) > len(base_errs):
                print(
                    f"!! {path.name}: verifier got worse "
                    f"({len(base_errs)} -> {len(errs)}); "
                    f"left {tmp.name} for inspection."
                )
                for e in errs:
                    if e not in base_errs:
                        print(f"   NEW: {e}")
                failed += 1
                continue
            tmp.replace(path)
            print(
                f"   wrote {path.name} "
                f"(verifier: {len(base_errs)} -> {len(errs)})"
            )

    if args.check:
        print(f"\n{changed} of {len(paths)} files would change.")
    else:
        print(f"\n{changed} of {len(paths)} files changed; {failed} failed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
