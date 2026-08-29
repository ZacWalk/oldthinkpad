"""Page layout analysis: split each page into text rows and regions.

Regions are areas that are not flowing text:

* ``table``  a ruled table found by PyMuPDF's line strategy
* ``box``    a ruled frame around text ("When Replacing", link lists)
* ``figure`` vector line art plus the labels and callout numbers on it
* ``flow``   an IBM step flowchart (numbered step boxes with Yes/No branches),
             kept as one drawing because its layout carries the logic

Everything else is returned as rows for the block builder.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re

import fitz

from .pdf import Page, Row, Span, group_rows

STEP_NUMBER = re.compile(r"\d{3}")
CONTINUED = re.compile(r"^\d{3}\s*\(continued\)", re.I)


@dataclass
class Region:
    kind: str
    rect: fitz.Rect
    drawings: list = field(default_factory=list)
    spans: list = field(default_factory=list)
    table: object = None
    page: Page | None = None
    index: int = 0  # figures: 1-based position on the page, for stable file names

    @property
    def x0(self) -> float:
        return self.rect.x0

    @property
    def y0(self) -> float:
        return self.rect.y0

    @property
    def y1(self) -> float:
        return self.rect.y1


@dataclass
class Layout:
    page: Page
    items: list  # Row or Region, top to bottom
    ends_in_flow: bool = False


# Geometry that also works for zero-width or zero-height rects.
def contains(outer, inner, tol: float = 0.5) -> bool:
    return (inner.x0 >= outer.x0 - tol and inner.y0 >= outer.y0 - tol
            and inner.x1 <= outer.x1 + tol and inner.y1 <= outer.y1 + tol)


def overlaps(a, b, tol: float = 0.0) -> bool:
    return a.x0 <= b.x1 + tol and b.x0 <= a.x1 + tol and a.y0 <= b.y1 + tol and b.y0 <= a.y1 + tol


def union(a, b) -> fitz.Rect:
    return fitz.Rect(min(a.x0, b.x0), min(a.y0, b.y0), max(a.x1, b.x1), max(a.y1, b.y1))


def gap(a, b) -> float:
    dx = max(0.0, max(a.x0, b.x0) - min(a.x1, b.x1))
    dy = max(0.0, max(a.y0, b.y0) - min(a.y1, b.y1))
    return max(dx, dy)


def centre_in(span: Span, rect, margin: float = 1.5) -> bool:
    return (rect.x0 - margin <= span.cx <= rect.x1 + margin
            and rect.y0 - margin <= span.cy <= rect.y1 + margin)


def is_heading(row: Row) -> bool:
    text = row.text
    return (row.bold and row.size >= 9.5 and len(text) < 140
            and len(re.findall(r"[A-Za-z]", text)) >= 3)  # not a step number or an "or" between titles


def segments(drawing: dict):
    """Axis-aligned line segments of a drawing as (x0, y0, x1, y1)."""
    for item in drawing["items"]:
        if item[0] == "l":
            p, q = item[1], item[2]
            if abs(p.y - q.y) < 0.6 or abs(p.x - q.x) < 0.6:
                yield (min(p.x, q.x), min(p.y, q.y), max(p.x, q.x), max(p.y, q.y))
        elif item[0] == "re":
            r = item[1]
            if r.height < 1.6 or r.width < 1.6:
                yield (r.x0, r.y0, r.x1, r.y1)
            else:
                yield (r.x0, r.y0, r.x1, r.y0)
                yield (r.x0, r.y1, r.x1, r.y1)
                yield (r.x0, r.y0, r.x0, r.y1)
                yield (r.x1, r.y0, r.x1, r.y1)


def straight_only(drawing: dict) -> bool:
    for item in drawing["items"]:
        if item[0] in ("c", "qu"):
            return False
        if item[0] == "l":
            p, q = item[1], item[2]
            if abs(p.y - q.y) > 0.6 and abs(p.x - q.x) > 0.6:
                return False
    return True


def step_boxes(spans: list[Span], segs: list[tuple]) -> list[Span]:
    """Bold three-digit step numbers drawn inside a small box."""
    found = []
    for span in spans:
        if not span.bold or not STEP_NUMBER.fullmatch(span.text.strip()):
            continue

        def edge(lo: float, hi: float) -> bool:
            return any(abs(s[1] - s[3]) < 0.6 and lo <= s[1] <= hi and s[0] <= span.x0 + 1
                       and s[2] >= span.x1 - 1 and s[2] - s[0] < 60 for s in segs)
        if edge(span.y0 - 7, span.y0 + 1.5) and edge(span.y1 - 1.5, span.y1 + 7):
            found.append(span)
    return found


def frame_of(rect, segs: list[tuple]) -> bool:
    """Do straight segments run along the edges of rect? The top edge may be
    broken by a title such as "When Replacing"."""
    def coverage(horizontal: bool, at: float, lo: float, hi: float) -> float:
        total = 0.0
        for x0, y0, x1, y1 in segs:
            if horizontal and abs(y1 - y0) < 0.6 and abs(y0 - at) < 1.5:
                total += max(0.0, min(x1, hi) - max(x0, lo))
            elif not horizontal and abs(x1 - x0) < 0.6 and abs(x0 - at) < 1.5:
                total += max(0.0, min(y1, hi) - max(y0, lo))
        return total / max(1.0, hi - lo)
    flat = [s for s in segs if abs(s[3] - s[1]) < 0.6]
    upright = [s for s in segs if abs(s[2] - s[0]) < 0.6]
    if not flat or not upright:
        return False
    top, bottom = min(s[1] for s in flat), max(s[1] for s in flat)
    left, right = min(s[0] for s in upright), max(s[0] for s in upright)
    return (coverage(True, top, left, right) >= 0.5 and coverage(True, bottom, left, right) >= 0.8
            and coverage(False, left, top, bottom) >= 0.8 and coverage(False, right, top, bottom) >= 0.8)


def cluster(drawings: list[dict], tol: float = 6.0) -> list[list[dict]]:
    """Group drawings whose padded rects come within `tol` of each other."""
    groups: list[list] = []  # [rect, members]
    for drawing in sorted(drawings, key=lambda d: d["rect"].y0):
        rect = drawing["rect"]
        hits = [g for g in groups if overlaps(g[0], rect, tol)]
        if not hits:
            groups.append([fitz.Rect(rect), [drawing]])
            continue
        keep = hits[0]
        keep[0] = union(keep[0], rect)
        keep[1].append(drawing)
        for other in hits[1:]:
            keep[0] = union(keep[0], other[0])
            keep[1].extend(other[1])
            groups.remove(other)
    merged = True  # merging can bring groups into range of each other
    while merged:
        merged = False
        for a in groups:
            for b in groups:
                if a is not b and overlaps(a[0], b[0], tol):
                    a[0] = union(a[0], b[0])
                    a[1].extend(b[1])
                    groups.remove(b)
                    merged = True
                    break
            if merged:
                break
    order = {id(d): i for i, d in enumerate(drawings)}
    return [sorted(g[1], key=lambda d: order[id(d)]) for g in groups]


def is_label(row: Row, body: float, on_art: bool) -> bool:
    """Is this row text set on a drawing rather than part of the page text?"""
    text = row.text
    if row.spans[0].callout and len(row.spans) > 1:
        return False  # a legend entry: callout then its label
    if re.match(r"(\d{1,2}\.|•|–|−)\s", text + " ") and len(text) > 3:
        return False
    short = len(text) <= 32 and len(text.split()) <= 5
    small = row.size < body - 0.4 or row.size > body + 3
    if on_art:
        return short or small
    return (small and short) or len(text.replace(" ", "")) <= 4


def analyse(page: Page, in_flow: bool = False) -> Layout:
    spans = list(page.spans)
    drawings = list(page.drawings)
    segs = [s for d in drawings for s in segments(d)]
    rows = group_rows(spans)
    if not rows and not drawings:
        return Layout(page, [], in_flow)
    body = page.body_size
    body_top = min([r.y0 for r in rows] + [d["rect"].y0 for d in drawings])
    body_bottom = max([r.y1 for r in rows] + [d["rect"].y1 for d in drawings])
    left = min([r.x0 for r in rows] + [d["rect"].x0 for d in drawings])
    right = max([r.x1 for r in rows] + [d["rect"].x1 for d in drawings])
    regions: list[Region] = []

    # 1. Step flowcharts: from the first step box (or the top, when continued)
    #    to the next heading.
    boxes = step_boxes(spans, segs)
    if len(boxes) == 1 and not any(re.fullmatch(r"Yes\s*No|Yes|No", r.text.strip()) for r in rows):
        boxes = []  # a lone boxed number is a label, not a flowchart
    first = rows[0] if rows else None
    continued = first is not None and bool(CONTINUED.match(first.text) or (in_flow and not is_heading(first)))
    ends_in_flow = False
    if boxes or continued:
        start = body_top if continued else min(b.y0 for b in boxes) - 3
        headings = [r for r in rows if r.y0 > start + 2 and is_heading(r)]
        end = body_bottom
        if headings:
            end = headings[0].y0 - 1
            rules = [s for s in segs if abs(s[3] - s[1]) < 0.6 and s[2] - s[0] > 40 and end - 9 <= s[1] <= end + 1]
            if rules:
                end = min(s[1] for s in rules) - 1
        else:
            ends_in_flow = True
        regions.append(Region("flow", fitz.Rect(left - 1, start, right + 1, end), page=page))

    def free(rect) -> bool:
        return not any(overlaps(r.rect, rect) for r in regions)

    # 2. Ruled tables.
    try:
        tables = page.page.find_tables().tables
    except Exception:  # noqa: BLE001 - PyMuPDF occasionally fails on odd geometry
        tables = []
    for table in tables:
        rect = fitz.Rect(table.bbox)
        if rect.width < 60 or table.row_count * table.col_count < 2 or not free(rect):
            continue
        words = " ".join(s.text for s in spans if centre_in(s, rect, 1)).split()
        codes = sum(1 for w in words if re.fullmatch(r"[\d/.,()-]+|[A-Z]{0,2}\d{1,3}[A-Za-z]?", w))
        if not words or codes >= 0.8 * len(words):
            continue  # a line drawing labelled with callouts or connector names, not a table
        regions.append(Region("table", rect, table=table, page=page))

    # 3. Frames and figures from the remaining line art.
    loose = [d for d in drawings if free(d["rect"])]
    figures: list[Region] = []
    for members in cluster(loose):
        rect = members[0]["rect"]
        for d in members[1:]:
            rect = union(rect, d["rect"])
        inner = [r for r in rows if contains(rect, r.rect, 1)]
        if rect.height <= 3 and rect.width >= 30 and not inner:
            continue  # a rule over a heading
        if rect.width <= 3 and not inner:
            continue  # a revision bar
        if all(straight_only(d) for d in members) and inner and any(len(r.text) > 25 for r in inner):
            if frame_of(rect, [s for d in members for s in segments(d)]):
                regions.append(Region("box", fitz.Rect(rect), drawings=members, page=page))
                continue
        if rect.width * rect.height < 40 and not inner:
            continue
        figure = Region("figure", fitz.Rect(rect), drawings=members, page=page)
        regions.append(figure)
        figures.append(figure)

    # 4. Labels on or just beside each figure.
    def in_other_region(row: Row) -> bool:
        return any(r.kind != "figure" and all(centre_in(s, r.rect, 2) for s in row.spans) for r in regions)

    claimed: set[int] = set()
    for figure in figures:
        art = fitz.Rect(figure.rect)
        for _ in range(2):
            for row in rows:
                if id(row) in claimed or is_heading(row) or in_other_region(row):
                    continue
                on_art = all(centre_in(s, art, 1) for s in row.spans)
                if not on_art and gap(row.rect, figure.rect) >= 12:
                    continue
                if is_label(row, body, on_art):
                    claimed.add(id(row))
                    figure.spans.extend(row.spans)
                    figure.rect = union(figure.rect, row.rect)
    merged = True  # figures that grew into each other are one figure
    while merged:
        merged = False
        for a in figures:
            for b in figures:
                if a is not b and overlaps(a.rect, b.rect):
                    a.rect = union(a.rect, b.rect)
                    a.drawings += b.drawings
                    a.spans += b.spans
                    figures.remove(b)
                    regions.remove(b)
                    merged = True
                    break
            if merged:
                break

    # 5. Rows inside tables, boxes and flowcharts belong to them; a box also
    #    takes the title set into its top edge.
    items: list = []
    for row in rows:
        if id(row) in claimed:
            continue
        owner = next((r for r in regions if r.kind in ("flow", "table", "box")
                      and all(centre_in(s, r.rect, 2) for s in row.spans)), None)
        if owner is None:
            owner = next((r for r in regions if r.kind == "box" and overlaps(r.rect, row.rect)
                          and row.y0 < r.rect.y0 < row.y1), None)
        if owner is not None:
            owner.spans.extend(row.spans)
        else:
            items.append(row)
    for region in regions:
        if region.kind == "flow":
            region.drawings = [d for d in drawings if contains(region.rect, d["rect"], 0.5)]
        items.append(region)
    items.sort(key=lambda item: (round(item.y0), item.x0))
    for number, figure in enumerate((i for i in items if isinstance(i, Region) and i.kind == "figure"), 1):
        figure.index = number
    return Layout(page, items, ends_in_flow)
