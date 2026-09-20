"""Scrape the MacDat IBM laptop spec tables into a tidy CSV.

Each model page carries one "Specifications" table: the header row names the
variants (or a single "Details" column), every later row is one spec whose cells
span variants via colspan. That is flattened to one row per
(page, variant, spec) so it can be pivoted or joined against products-site.csv.

Pages are cached under tmp/macdat/ so re-parsing never re-fetches. Content is
(c) The MacDat Network - this is for local reference, not redistribution.

Usage:
    python tools/macdat_scrape.py
    python tools/macdat_scrape.py --output macdat-specs.csv --delay 1.5
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

from bs4 import BeautifulSoup

INDEX = "https://macdat.net/laptops/ibm_home.php"
BASE = "https://macdat.net/laptops/"
UA = "oldthinkpad-research/1.0 (personal archival project)"
WS_RE = re.compile(r"\s+")


def fetch(url: str, cache_dir: Path, delay: float) -> str:
    cached = cache_dir / (urllib.parse.quote(url, safe="") + ".html")
    if cached.exists():
        return cached.read_text(encoding="utf-8")
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(request, timeout=30) as response:
        html = response.read().decode("utf-8", "replace")
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached.write_text(html, encoding="utf-8")
    time.sleep(delay)
    return html


def cell_text(cell) -> str:
    for br in cell.find_all("br"):
        br.replace_with("\n")
    parts = [WS_RE.sub(" ", p).strip() for p in cell.get_text().split("\n")]
    return " | ".join(p for p in parts if p)


def index_pages(html: str) -> list[tuple[str, str, str]]:
    """Return (series, link_text, url) in document order, de-duplicated by url."""
    soup = BeautifulSoup(html, "html.parser")
    series = ""
    seen: set[str] = set()
    out = []
    for node in soup.find_all(["h2", "a"]):
        if node.name == "h2":
            series = WS_RE.sub(" ", node.get_text(" ", strip=True))
            continue
        href = node.get("href", "")
        if not href.startswith("ibm/") or href.endswith("docs.php"):
            continue
        url = BASE + href
        if url in seen:
            continue
        seen.add(url)
        out.append((series, WS_RE.sub(" ", node.get_text(" ", strip=True)), url))
    return out


def parse_specs(html: str, url: str, series: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    title = soup.find("h1")
    title = WS_RE.sub(" ", title.get_text(" ", strip=True)) if title else ""

    table = next(
        (t for t in soup.find_all("table") if "Specification" in t.get_text()), None
    )
    if table is None:
        return []
    rows = table.find_all("tr")
    header = next(
        (r for r in rows if r.find(["th", "td"]).get_text(strip=True) == "Spec"), None
    )
    if header is None:
        return []

    variants = [cell_text(c) for c in header.find_all(["th", "td"])[1:]]
    # Single-variant pages label the one column "Details".
    if variants == ["Details"]:
        variants = [title]

    page = url.rsplit("/", 1)[-1].removesuffix(".php")
    out = []
    for row in rows[rows.index(header) + 1 :]:
        cells = row.find_all(["th", "td"])
        if len(cells) < 2:
            continue
        spec = cell_text(cells[0])
        column = 0
        for cell in cells[1:]:
            span = int(cell.get("colspan") or 1)
            value = cell_text(cell)
            for variant in variants[column : column + span]:
                out.append(
                    {
                        "series": series,
                        "page": page,
                        "model": title,
                        "variant": variant,
                        "spec": spec,
                        "value": value,
                        "url": url,
                    }
                )
            column += span
    return out


def main(argv: list[str] | None = None) -> int:
    root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=root / "macdat-specs.csv")
    parser.add_argument("--cache-dir", type=Path, default=root / "tmp" / "macdat")
    parser.add_argument(
        "--delay", type=float, default=1.0, help="seconds between fetches"
    )
    parser.add_argument("--limit", type=int, help="only scrape the first N pages")
    parser.add_argument(
        "--wide",
        action="store_true",
        help="one row per variant with a column per spec, instead of tidy long form",
    )
    args = parser.parse_args(argv)

    pages = index_pages(fetch(INDEX, args.cache_dir, args.delay))
    if args.limit:
        pages = pages[: args.limit]
    print(f"{len(pages)} model pages", file=sys.stderr)

    records = []
    empty = []
    for series, _text, url in pages:
        parsed = parse_specs(fetch(url, args.cache_dir, args.delay), url, series)
        if not parsed:
            empty.append(url)
        records.extend(parsed)

    if args.wide:
        specs = list(dict.fromkeys(r["spec"] for r in records))
        fields = ["series", "page", "model", "variant", *specs, "url"]
        wide: dict[tuple[str, str], dict] = {}
        for r in records:
            row = wide.setdefault(
                (r["page"], r["variant"]),
                {k: r[k] for k in ("series", "page", "model", "variant", "url")},
            )
            row[r["spec"]] = r["value"]
        out_rows = list(wide.values())
    else:
        fields = ["series", "page", "model", "variant", "spec", "value", "url"]
        out_rows = records

    with args.output.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fields, restval="")
        writer.writeheader()
        writer.writerows(out_rows)

    print(
        f"{args.output}: {len(out_rows):,} rows from {len(pages) - len(empty)} pages",
        file=sys.stderr,
    )
    for url in empty:
        print(f"  no spec table: {url}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
