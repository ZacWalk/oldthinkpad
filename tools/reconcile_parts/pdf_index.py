"""Phase A: build a per-page text index of every PDF under web/static/pdf.

tools/extracted_pdfs.json only ever captured cover-page front matter (~360
chars per document), which is not enough to corroborate anything. This builds
the real thing: one record per page, so later phases can confirm facts against
a specific page and emit deep links (`/static/pdf/<file>#page=N`).

    python -m tools.reconcile_parts.pdf_index          # build the index
    python -m tools.reconcile_parts.pdf_index --stats  # summarise existing
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

import fitz

from .textnorm import MT_RE, normalise

PDF_DIR = Path("web/static/pdf")
INDEX_PATH = Path("tools/pdf_page_index.json")

# Below this, a page is a scan with no usable text layer.
MIN_TEXT_CHARS = 200

# Dot leaders ("Checkout Guide . . . . . 127") mark a contents page. Those pages
# quote every heading in the manual and would otherwise win every text match.
DOT_LEADER_RE = re.compile(r"(?:\.\s){4,}")
TOC_LEADER_THRESHOLD = 3


def extract_document(path: Path) -> dict:
    doc = fitz.open(path)
    pages = []
    try:
        bookmarks = [
            {"level": level, "title": normalise(title), "page": page}
            for level, title, page in doc.get_toc()
            if page > 0
        ]
        for number in range(doc.page_count):
            raw = doc[number].get_text("text")
            text = normalise(raw)
            pages.append(
                {
                    "page": number + 1,
                    "chars": len(text),
                    "text": text,
                    "mt_codes": sorted(set(MT_RE.findall(text))),
                    "is_toc": len(DOT_LEADER_RE.findall(text)) >= TOC_LEADER_THRESHOLD,
                }
            )
    finally:
        doc.close()

    usable = [p for p in pages if p["chars"] >= MIN_TEXT_CHARS]
    return {
        "filename": path.name,
        "pages": len(pages),
        "usable_pages": len(usable),
        "needs_ocr": not usable,
        "bookmarks": bookmarks,
        "page_texts": pages,
    }


def build(pdf_dir: Path = PDF_DIR, out: Path = INDEX_PATH) -> dict:
    documents = []
    for path in sorted(pdf_dir.glob("*.pdf")):
        try:
            documents.append(extract_document(path))
        except Exception as exc:  # a corrupt PDF must not abort the whole run
            print(f"  !! {path.name}: {exc}", file=sys.stderr)
            documents.append(
                {
                    "filename": path.name,
                    "pages": 0,
                    "usable_pages": 0,
                    "needs_ocr": True,
                    "error": str(exc),
                    "bookmarks": [],
                    "page_texts": [],
                }
            )
        print(f"  {documents[-1]['filename']:52} {documents[-1]['usable_pages']:4}/{documents[-1]['pages']:4} pages")

    index = {"documents": documents}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
    return index


def load(path: Path = INDEX_PATH) -> dict:
    if not path.exists():
        raise SystemExit(
            f"{path} not found - run `python -m tools.reconcile_parts.pdf_index` first"
        )
    return json.loads(path.read_text(encoding="utf-8"))


def summarise(index: dict) -> None:
    docs = index["documents"]
    pages = sum(d["pages"] for d in docs)
    usable = sum(d["usable_pages"] for d in docs)
    chars = sum(p["chars"] for d in docs for p in d["page_texts"])
    ocr = [d["filename"] for d in docs if d["needs_ocr"]]
    bookmarks = sum(len(d.get("bookmarks", [])) for d in docs)
    with_marks = sum(1 for d in docs if d.get("bookmarks"))
    toc_pages = sum(1 for d in docs for p in d["page_texts"] if p.get("is_toc"))
    print(f"documents      : {len(docs)}")
    print(f"pages          : {pages}")
    print(f"usable pages   : {usable} ({usable / pages:.1%})")
    print(f"indexed chars  : {chars:,}")
    print(f"bookmarks      : {bookmarks} across {with_marks} documents")
    print(f"contents pages : {toc_pages} (excluded from text matching)")
    print(f"needs OCR      : {len(ocr)} -> {', '.join(ocr) if ocr else '(none)'}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stats", action="store_true", help="summarise the existing index")
    parser.add_argument("--show", nargs=2, metavar=("PDF", "PAGE"), help="print one page's text")
    parser.add_argument("--span", type=int, default=1, help="with --show, how many pages to print")
    args = parser.parse_args(argv)

    if args.show:
        index = load()
        name, first = args.show[0], int(args.show[1])
        doc = next((d for d in index["documents"] if d["filename"] == name), None)
        if doc is None:
            raise SystemExit(f"{name} is not in the index")
        for page in doc["page_texts"]:
            if first <= page["page"] < first + args.span:
                print(f"--- {name} p.{page['page']} ({page['chars']} chars) ---")
                print(page["text"])
                print()
        return 0

    index = load() if args.stats else build()
    summarise(index)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
