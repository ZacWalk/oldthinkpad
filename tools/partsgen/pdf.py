"""Text and vector access to the IBM SCRIPT/VS maintenance manuals.

The HMMs were typeset with SCRIPT/VS and distilled to PDF, so every page has a
real text layer and vector line art. A few BookMaster fonts encode symbols in
private positions; `clean_text` maps them back to Unicode. Running footers
carry the printed page number, which cross-references ("on page 26") use.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
import re

import fitz

fitz.TOOLS.mupdf_display_errors(False)

PDF_DIR = Path(__file__).resolve().parents[2] / "web" / "static" / "pdf"

# BookMaster private-use and substituted glyphs, checked against the rendered pages.
SYMBOLS = {"\uf6d9": "©", "\uf6da": "®", "\uf6db": "™", "Ø": "☐"}
# Adobe Symbol's sans-serif marks (the PSREF book).
SYMBOL_FONT = {"\uf8e8": "®", "\uf8e9": "©", "\uf8ea": "™"}
CALLOUT = re.compile(r"\.([0-9ð]{1,2}|[A-Z])/")


@dataclass
class Span:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    baseline: float
    font: str
    size: float
    bold: bool
    italic: bool
    color: int
    horizontal: bool = True
    callout: str | None = None  # number or letter of a reverse-video callout marker
    seq: int = 0  # position in the content stream

    @property
    def rect(self) -> fitz.Rect:
        return fitz.Rect(self.x0, self.y0, self.x1, self.y1)

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2


class Row:
    """Spans sharing a baseline, left to right."""

    def __init__(self, spans: list[Span]):
        self.spans = sorted(spans, key=lambda s: s.x0)

    x0 = property(lambda self: min(s.x0 for s in self.spans))
    x1 = property(lambda self: max(s.x1 for s in self.spans))
    y0 = property(lambda self: min(s.y0 for s in self.spans))
    y1 = property(lambda self: max(s.y1 for s in self.spans))
    size = property(lambda self: max(s.size for s in self.spans))
    rect = property(lambda self: fitz.Rect(self.x0, self.y0, self.x1, self.y1))

    @property
    def baseline(self) -> float:
        return max(self.spans, key=lambda s: len(s.text.strip())).baseline

    @property
    def text(self) -> str:
        return join_spans(self.spans)

    @property
    def bold(self) -> bool:
        return all(s.bold for s in self.spans if s.text.strip() and not s.callout)

    def __repr__(self) -> str:
        return f"Row({self.x0:.0f},{self.y0:.0f}: {self.text!r})"


def join_spans(spans: list[Span]) -> str:
    out = ""
    previous = None
    for span in spans:
        text = f"[{span.callout}]" if span.callout else span.text
        if (
            previous is not None
            and span.x0 - previous.x1 > 1.2
            and not out.endswith(" ")
            and not text.startswith(" ")
        ):
            out += " "
        out += text
        previous = span
    return re.sub(r"\s+", " ", out).strip()


def clean_text(text: str, font: str) -> str:
    if font.startswith("BookMaster"):
        text = text.replace("\x9f", "•").replace("ð", "0")
        for code, char in SYMBOLS.items():
            text = text.replace(code, char)
    for code, char in SYMBOL_FONT.items():
        text = text.replace(code, char)
    text = re.sub(r"[\x00-\x08\x0b-\x1f]", "", text)  # dingbats with no Unicode meaning
    return text.replace("\u00a0", " ")


def smart_quotes(spans: list[Span]) -> None:
    """Some fonts lost their curly quotes; restore them from context."""
    previous = " "
    for span in spans:
        if "\ufffd" in span.text:
            chars = []
            for char in span.text:
                if char == "\ufffd":
                    char = "“" if previous in " (/\u2014-" else "”"
                chars.append(char)
                previous = char
            span.text = "".join(chars)
        elif span.text:
            previous = span.text[-1]


class Page:
    def __init__(self, document: "Document", number: int):
        self.document = document
        self.number = number  # 1-based physical page
        self.page = document.doc[number - 1]
        self.rect = self.page.rect

    @cached_property
    def _all_spans(self) -> list[Span]:
        spans = []
        for block in self.page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                horizontal = abs(line["dir"][0] - 1) < 0.01
                for raw in line["spans"]:
                    if not raw["text"].strip():
                        continue
                    font = raw["font"]
                    bold = bool(raw["flags"] & 16) or "Bold" in font
                    italic = (
                        bool(raw["flags"] & 2) or "Oblique" in font or "Italic" in font
                    )
                    x0, y0, x1, y1 = raw["bbox"]
                    base = dict(
                        x0=x0,
                        y0=y0,
                        x1=x1,
                        y1=y1,
                        baseline=raw["origin"][1],
                        font=font,
                        size=round(raw["size"], 1),
                        bold=bold,
                        italic=italic,
                        color=raw["color"],
                        horizontal=horizontal,
                    )
                    marks = CALLOUT.findall(raw["text"]) if "Reverse" in font else []
                    if marks and CALLOUT.sub("", raw["text"]).strip() == "":
                        width = (x1 - x0) / len(marks)
                        for i, mark in enumerate(marks):
                            spans.append(
                                Span(
                                    text=mark.replace("ð", "0"),
                                    **{
                                        **base,
                                        "x0": x0 + i * width,
                                        "x1": x0 + (i + 1) * width,
                                    },
                                    callout=mark.replace("ð", "0"),
                                )
                            )
                    else:
                        spans.append(Span(text=clean_text(raw["text"], font), **base))
        for seq, span in enumerate(spans):
            span.seq = seq
        return spans

    @cached_property
    def footer_spans(self) -> list[Span]:
        top = self.document.footer_top
        return [s for s in self._all_spans if top is not None and s.y0 >= top]

    @cached_property
    def spans(self) -> list[Span]:
        """Body text, without the running footer."""
        top = self.document.footer_top
        body = [s for s in self._all_spans if top is None or s.y0 < top]
        rows = group_rows(body)
        for row in rows:
            smart_quotes(row.spans)
        if rows and rows[0].text.strip() in self.document.running_heads:
            rows = rows[1:]
        return [s for row in rows for s in row.spans]

    @cached_property
    def printed_number(self) -> int | None:
        for span in self.footer_spans:
            if re.fullmatch(r"\d{1,4}", span.text.strip()):
                return int(span.text)
        return None

    @cached_property
    def drawings(self) -> list[dict]:
        """Vector paths. Rects are padded by half the stroke width: a horizontal
        rule otherwise has an empty rect, which PyMuPDF never intersects."""
        out = []
        for drawing in self.page.get_drawings():
            r = drawing["rect"]
            pad = max(0.3, (drawing.get("width") or 0) / 2)
            out.append(
                {
                    **drawing,
                    "rect": fitz.Rect(r.x0 - pad, r.y0 - pad, r.x1 + pad, r.y1 + pad),
                }
            )
        return out

    @cached_property
    def body_size(self) -> float:
        return self.document.body_size

    def rows(self, spans: list[Span] | None = None) -> list[Row]:
        return group_rows(self.spans if spans is None else spans)


def group_rows(spans: list[Span]) -> list[Row]:
    """Group horizontal spans by baseline; rotated spans become rows of their own."""
    rows: list[list[Span]] = []
    for span in sorted(spans, key=lambda s: (round(s.baseline, 1), s.x0)):
        if not span.horizontal:
            rows.append([span])
            continue
        for row in reversed(rows[-4:]):
            anchor = row[0]
            if (
                anchor.horizontal
                and abs(anchor.baseline - span.baseline) <= max(1.2, 0.3 * span.size)
                and all(span.x0 >= s.x1 - 1 or span.x1 <= s.x0 + 1 for s in row)
            ):
                row.append(span)
                break
        else:
            rows.append([span])
    return sorted((Row(r) for r in rows), key=lambda r: (r.baseline, r.x0))


@dataclass
class TocEntry:
    level: int
    title: str
    page: int


class Document:
    def __init__(self, filename: str):
        self.filename = filename
        self.key = re.sub(r"[^a-z0-9]+", "-", Path(filename).stem.lower()).strip("-")
        self.doc = fitz.open(PDF_DIR / filename)
        self.page_count = self.doc.page_count
        self._pages: dict[int, Page] = {}

    def page(self, number: int) -> Page:
        if number not in self._pages:
            self._pages[number] = Page(self, number)
        return self._pages[number]

    @cached_property
    def body_size(self) -> float:
        """The usual body font size (8 pt in every HMM)."""
        sizes = Counter()
        for number in range(1, self.page_count + 1, max(1, self.page_count // 30)):
            for span in self.page(number).spans:
                sizes[span.size] += len(span.text)
        return sizes.most_common(1)[0][0] if sizes else 8.0

    @cached_property
    def margins(self) -> dict[int, float]:
        """Left text margin of odd (1) and even (0) pages; SCRIPT/VS mirrors them."""
        by_parity: dict[int, Counter] = {0: Counter(), 1: Counter()}
        for number in range(1, self.page_count + 1):
            starts = Counter(
                round(s.x0)
                for s in self.page(number).spans
                if s.size == self.body_size and not s.callout
            )
            if starts:
                by_parity[number % 2][
                    min(x for x, n in starts.items() if n >= max(starts.values()) / 2)
                ] += 1
        return {
            parity: (counts.most_common(1)[0][0] if counts else 0.0)
            for parity, counts in by_parity.items()
        }

    def shift(self, number: int) -> float:
        """How far page `number` sits right of an odd page; subtract to compare indents."""
        return self.margins[number % 2] - self.margins[1]

    @cached_property
    def vocabulary(self) -> set[str]:
        """Words as printed, for telling a line-end hyphenation from a compound."""
        words: set[str] = set()
        for page in self.doc:
            for word in re.findall(r"[A-Za-z]+(?:-[A-Za-z]+)*", page.get_text()):
                words.add(word.lower())
        return words

    @cached_property
    def toc(self) -> list[TocEntry]:
        entries = []
        for level, title, page in self.doc.get_toc():
            title = re.sub(r"\s+", " ", title.replace("\ufffd", "")).strip(" ,")
            if page >= 1:
                entries.append(TocEntry(level, title, page))
        return entries

    @cached_property
    def _edges(self) -> tuple[float | None, set[str]]:
        """(top of the running-footer band, running heads), from one pass over the pages.

        The footer band is the usual position of each page's last line. A running
        head is a short all-caps label set at the top of several pages ("PARTS LIST").
        """
        bottoms, tops = Counter(), Counter()
        for page in self.doc:
            lines = [
                line
                for block in page.get_text("dict")["blocks"]
                for line in block.get("lines", [])
                if "".join(s["text"] for s in line["spans"]).strip()
            ]
            if not lines:
                continue
            last = max(lines, key=lambda line: line["bbox"][1])
            if re.search(r"\d", "".join(s["text"] for s in last["spans"])):
                bottoms[round(last["bbox"][1])] += 1
            top = min(lines, key=lambda line: line["bbox"][1])
            first = "".join(s["text"] for s in top["spans"]).strip()
            heading = all(
                s["size"] >= 9.5 and (s["flags"] & 16 or "Bold" in s["font"])
                for s in top["spans"]
                if s["text"].strip()
            )
            if (
                first[:1].isalpha()
                and first.isupper()
                and len(first) <= 30
                and not heading
            ):
                tops[first] += 1
        footer = None
        if bottoms:
            y, count = bottoms.most_common(1)[0]
            footer = y - 3 if count >= self.page_count * 0.25 else None
        return footer, {text for text, count in tops.items() if count >= 3}

    @property
    def footer_top(self) -> float | None:
        return self._edges[0]

    @property
    def running_heads(self) -> set[str]:
        return self._edges[1]

    @cached_property
    def printed_pages(self) -> dict[int, int]:
        """Printed page number -> physical page, for the body of the manual."""
        mapping: dict[int, int] = {}
        for number in range(1, self.page_count + 1):
            printed = self.page(number).printed_number
            if printed is not None and printed not in mapping:
                mapping[printed] = number
        return mapping

    def physical(self, printed: int) -> int | None:
        if printed in self.printed_pages:
            return self.printed_pages[printed]
        # Pages without a footer (full-page figures) fall between numbered neighbours.
        below = [p for p in self.printed_pages if p < printed]
        if below:
            nearest = max(below)
            guess = self.printed_pages[nearest] + (printed - nearest)
            if guess <= self.page_count:
                return guess
        return None


_DOCUMENTS: dict[str, Document] = {}


def document(filename: str) -> Document:
    if filename not in _DOCUMENTS:
        _DOCUMENTS[filename] = Document(filename)
    return _DOCUMENTS[filename]
