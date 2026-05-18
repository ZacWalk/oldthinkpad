"""Phase E: build a section-scoped review queue for whatever A-D could not settle.

Phases A-D are deterministic and handle the bulk. What is left needs judgement:
OCR artefacts that no majority vote can arbitrate, FRU numbers absent from
every linked manual, and structural findings the cleanup audit rates as
"review".

This assembles one self-contained packet per section - the section HTML, the
specific findings, and (where known) the text of the manual page that covers
it - so a model can review a ~2 KB unit against grounded evidence instead of
being handed a 390 KB file. Packets are emitted worst-first.

    python -m tools.reconcile_parts.review_queue
    python -m tools.reconcile_parts.review_queue --write --limit 50
"""
from __future__ import annotations

import argparse
import collections
from dataclasses import dataclass, asdict, field
import json
from pathlib import Path
import re

from bs4 import BeautifulSoup

from .cleanup_html import source_findings
from .crossref import score_documents
from .pdf_index import load as load_pdf_index

PARTS_DIR = Path("web/templates/parts")
SECTIONS_PATH = Path("web/data/parts_pdf_sections.json")
QUEUE_PATH = Path("tools/review_queue.json")
REPORT_PATH = Path("tools/corroboration_report.json")

# Roughly 4 chars per token; keep the grounding excerpt bounded.
MAX_PDF_EXCERPT = 6000
MAX_SECTION_CHARS = 20000

SEVERITY = {"high": 3, "review": 2, "low": 1}

# Findings a script can settle without judgement. Sending 2,246 whitespace and
# empty-element reports to a model would be pure waste - they belong in
# cleanup_html, not here.
MECHANICAL_KINDS = {"repeated-nbsp", "empty-element"}


@dataclass
class Packet:
    code: str
    section_id: str
    title: str
    priority: int
    findings: list[str] = field(default_factory=list)
    section_html: str = ""
    manual_pdf: str = ""
    manual_page: int = 0
    manual_text: str = ""


def _articles(path: Path) -> list[tuple[str, str, int, str]]:
    """(section_id, title, start_line, html) for each section in a template."""
    source = path.read_text(encoding="utf-8")
    offset = source.partition("{% raw %}")[0].count("\n")
    inner = source.partition("{% raw %}")[2].partition("{% endraw %}")[0]
    soup = BeautifulSoup(inner, "html.parser")
    out = []
    for article in soup.find_all("article", class_="doc-section"):
        if not article.get("id"):
            continue
        heading = article.find("h3", class_="doc-section-title")
        title = " ".join(heading.get_text(" ", strip=True).split()).rstrip("#").strip() if heading else ""
        out.append((article["id"], title, offset + (article.sourceline or 1), str(article)))
    return out


def _findings_by_line(path: Path) -> list[tuple[int, str, str]]:
    try:
        return [
            (f.line, f.confidence, f"{f.kind}: {f.message}")
            for f in source_findings(path.read_text(encoding="utf-8"))
            if f.kind not in MECHANICAL_KINDS
        ]
    except ValueError:
        return []


def build_packets() -> list[Packet]:
    index = load_pdf_index()
    codes = sorted(p.stem for p in PARTS_DIR.glob("*.html"))
    links = score_documents(codes, index)
    sections_map = json.loads(SECTIONS_PATH.read_text(encoding="utf-8")) if SECTIONS_PATH.exists() else {}

    unverified: dict[tuple[str, str], list[str]] = collections.defaultdict(list)
    if REPORT_PATH.exists():
        report = json.loads(REPORT_PATH.read_text(encoding="utf-8"))
        for row in report.get("frus", []):
            if row["verdict"] != "confirmed":
                unverified[(row["code"], "")].append(row["fru"])

    page_text = {
        (doc["filename"], page["page"]): page["text"]
        for doc in index["documents"]
        for page in doc["page_texts"]
    }

    packets: list[Packet] = []
    for code in codes:
        path = PARTS_DIR / f"{code}.html"
        findings = _findings_by_line(path)
        articles = _articles(path)
        bounds = [(start, articles[i + 1][2] if i + 1 < len(articles) else 10**9)
                  for i, (_, _, start, _) in enumerate(articles)]

        for (section_id, title, start, html), (lo, hi) in zip(articles, bounds):
            hits = [(conf, msg) for line, conf, msg in findings if lo <= line < hi]
            linked = sections_map.get(code, {}).get(section_id)

            priority = sum(SEVERITY.get(conf, 1) for conf, _ in hits)
            if not linked:
                priority += 2  # no manual to check it against
            if not hits and linked:
                continue  # clean and grounded - nothing to review

            packet = Packet(
                code=code,
                section_id=section_id,
                title=title,
                priority=priority,
                findings=[f"[{conf}] {msg}" for conf, msg in hits] or ["no corroborating manual page"],
                section_html=html[:MAX_SECTION_CHARS],
            )
            if linked:
                best = linked[0]
                packet.manual_pdf = best["pdf"]
                packet.manual_page = best["page"]
                packet.manual_text = page_text.get((best["pdf"], best["page"]), "")[:MAX_PDF_EXCERPT]
            packets.append(packet)

    packets.sort(key=lambda p: (-p.priority, p.code, p.section_id))
    return packets


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="write the queue to disk")
    parser.add_argument("--limit", type=int, default=0, help="cap the number of packets written")
    args = parser.parse_args(argv)

    packets = build_packets()
    if args.limit:
        packets = packets[: args.limit]

    grounded = sum(1 for p in packets if p.manual_text)
    chars = sum(len(p.section_html) + len(p.manual_text) for p in packets)
    print(f"sections needing review : {len(packets)}")
    print(f"  with manual grounding : {grounded}")
    print(f"  estimated review cost : ~{chars // 4:,} tokens across {len(packets)} packets")
    print(f"  median packet size    : ~{(chars // max(len(packets), 1)) // 4:,} tokens")
    print(f"  (mechanical findings excluded: {', '.join(sorted(MECHANICAL_KINDS))})")

    kinds = collections.Counter(
        f.split("] ", 1)[-1].split(":", 1)[0] for p in packets for f in p.findings
    )
    print("\ntop finding kinds:")
    for kind, count in kinds.most_common(8):
        print(f"  {count:5}  {kind}")

    print("\nhighest priority sections:")
    for p in packets[:10]:
        print(f"  [{p.priority:2}] {p.code} #{p.section_id} - {len(p.findings)} finding(s)"
              f"{' (grounded)' if p.manual_text else ''}")

    if args.write:
        QUEUE_PATH.write_text(json.dumps([asdict(p) for p in packets], indent=2), encoding="utf-8")
        print(f"\nwrote {QUEUE_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
