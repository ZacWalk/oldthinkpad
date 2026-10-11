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

from dataclasses import dataclass, field, replace
from types import SimpleNamespace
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
    return (
        inner.x0 >= outer.x0 - tol
        and inner.y0 >= outer.y0 - tol
        and inner.x1 <= outer.x1 + tol
        and inner.y1 <= outer.y1 + tol
    )


def overlaps(a, b, tol: float = 0.0) -> bool:
    return (
        a.x0 <= b.x1 + tol
        and b.x0 <= a.x1 + tol
        and a.y0 <= b.y1 + tol
        and b.y0 <= a.y1 + tol
    )


def union(a, b) -> fitz.Rect:
    return fitz.Rect(min(a.x0, b.x0), min(a.y0, b.y0), max(a.x1, b.x1), max(a.y1, b.y1))


def gap(a, b) -> float:
    dx = max(0.0, max(a.x0, b.x0) - min(a.x1, b.x1))
    dy = max(0.0, max(a.y0, b.y0) - min(a.y1, b.y1))
    return max(dx, dy)


def centre_in(span: Span, rect, margin: float = 1.5) -> bool:
    return (
        rect.x0 - margin <= span.cx <= rect.x1 + margin
        and rect.y0 - margin <= span.cy <= rect.y1 + margin
    )


PART_NUMBER = re.compile(r"^(?:\d{2}[A-Z]\d{4}|\d{7})$")


def is_heading(row: Row) -> bool:
    text = row.text
    return (
        row.bold
        and row.size >= 9.5
        and len(text) < 140
        and len(re.findall(r"[A-Za-z]", text)) >= 3
    )  # not a step number or an "or" between titles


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
            return any(
                abs(s[1] - s[3]) < 0.6
                and lo <= s[1] <= hi
                and s[0] <= span.x0 + 1
                and s[2] >= span.x1 - 1
                and s[2] - s[0] < 60
                for s in segs
            )

        if edge(span.y0 - 7, span.y0 + 1.5) and edge(span.y1 - 1.5, span.y1 + 7):
            found.append(span)
    return found


def _edge_coverage(
    segs: list[tuple], horizontal: bool, at: float, lo: float, hi: float
) -> float:
    total = 0.0
    for x0, y0, x1, y1 in segs:
        if horizontal and abs(y1 - y0) < 0.6 and abs(y0 - at) < 1.5:
            total += max(0.0, min(x1, hi) - max(x0, lo))
        elif not horizontal and abs(x1 - x0) < 0.6 and abs(x0 - at) < 1.5:
            total += max(0.0, min(y1, hi) - max(y0, lo))
    return total / max(1.0, hi - lo)


def _has_top_title(rows: list[Row], left: float, top: float, right: float) -> bool:
    return any(
        r.x0 >= left - 2 and r.x1 <= right + 2 and r.y0 < top + 2.5 < r.y1 for r in rows
    )


def frame_of(rect, segs: list[tuple], rows: list[Row] | None = None) -> bool:
    """Do straight segments run along the edges of rect? The top edge may be
    broken by a title such as "When Replacing" or a long "Safety Notice" line."""
    flat = [s for s in segs if abs(s[3] - s[1]) < 0.6]
    upright = [s for s in segs if abs(s[2] - s[0]) < 0.6]
    if not flat or not upright:
        return False
    top, bottom = min(s[1] for s in flat), max(s[1] for s in flat)
    left, right = min(s[0] for s in upright), max(s[0] for s in upright)
    top_cov = _edge_coverage(segs, True, top, left, right)
    top_ok = top_cov >= 0.5 or (
        top_cov >= 0.08 and rows is not None and _has_top_title(rows, left, top, right)
    )
    return (
        top_ok
        and _edge_coverage(segs, True, bottom, left, right) >= 0.8
        and _edge_coverage(segs, False, left, top, bottom) >= 0.8
        and _edge_coverage(segs, False, right, top, bottom) >= 0.8
    )


def extract_boxes(
    members: list[dict], rows: list[Row], page_segs: list[tuple] = ()
) -> list[fitz.Rect]:
    """Split a straight-line cluster into one or more stacked ruled boxes.

    SCRIPT/VS often puts one box's bottom rule into the same PDF path as the
    next box's top and sides, so `cluster()` merges stacked Safety Notice or
    Attention boxes together. Grouping matching left/right vertical edge pairs
    recovers each individual box cleanly. A box above a table can likewise
    have its bottom rule in the table's path, so `page_segs` may close it.
    """
    segs = [s for d in members for s in segments(d)]
    upright = [s for s in segs if abs(s[2] - s[0]) < 0.6 and s[3] - s[1] >= 18]
    if len(upright) < 2:
        return []
    # Group vertical edges by shared (y_top, y_bot) band.
    bands: list[list[tuple]] = []
    for seg in sorted(upright, key=lambda s: (s[1], s[3], s[0])):
        hit = next(
            (
                b
                for b in bands
                if abs(b[0][1] - seg[1]) <= 2.0 and abs(b[0][3] - seg[3]) <= 2.0
            ),
            None,
        )
        if hit is not None:
            hit.append(seg)
        else:
            bands.append([seg])
    boxes: list[fitz.Rect] = []
    for band in bands:
        left = min(s[0] for s in band)
        right = max(s[2] for s in band)
        if right - left < 60:
            return []
        # Reject bands that have interior vertical dividers (schematics/tables, not boxes).
        if any(left + 2.0 < s[0] < right - 2.0 for s in band):
            return []
        top = min(s[1] for s in band)
        bottom = max(s[3] for s in band)
        top_cov = _edge_coverage(segs, True, top, left, right)
        top_ok = top_cov >= 0.5 or (
            top_cov >= 0.08 and _has_top_title(rows, left, top, right)
        )
        if not (
            top_ok
            and _edge_coverage(page_segs or segs, True, bottom, left, right) >= 0.8
            and _edge_coverage(segs, False, left, top, bottom) >= 0.8
            and _edge_coverage(segs, False, right, top, bottom) >= 0.8
        ):
            return []
        box_rect = fitz.Rect(left, top, right, bottom)
        inner = [r for r in rows if contains(box_rect, r.rect, 1.5)]
        if not inner or not any(len(r.text) > 15 for r in inner):
            return []
        boxes.append(box_rect)
    # Every upright segment in the cluster must belong to one of the recovered boxes.
    return boxes if boxes else []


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
    if len(row.spans) > 1 and PART_NUMBER.match(row.spans[-1].text.strip()):
        return False  # a parts-list row directly under an exploded view
    if row.bold and re.match(r"Index\b", text):
        return False  # the parts list's column heads
    if re.match(r"(\d{1,2}\.|•|–|−)\s", text + " ") and len(text) > 3:
        return False
    short = len(text) <= 32 and len(text.split()) <= 5
    small = row.size < body - 0.4 or row.size > body + 3
    if on_art:
        return short or small
    return (small and short) or len(text.replace(" ", "")) <= 4


def join_split_labels(items: list) -> list:
    """Reunite a legend number with the two labels centred above and below it."""
    out = list(items)
    for i in range(len(out) - 2, 0, -1):
        above, marker, below = out[i - 1 : i + 2]
        if (
            not all(
                isinstance(r, Row) and len(r.spans) == 1 for r in out[i - 1 : i + 2]
            )
            or not marker.spans[0].callout
            or above.spans[0].callout
            or below.spans[0].callout
            or abs(above.x0 - below.x0) > 1
            or above.x0 <= marker.x1
            or abs(above.baseline + below.baseline - 2 * marker.baseline) > 1
            or below.baseline - above.baseline > 5 * marker.size
        ):
            continue
        first, second = above.spans[0], below.spans[0]
        x0 = first.x1 + 1
        out[i - 1 : i + 2] = [
            Row(
                [
                    marker.spans[0],
                    replace(first, baseline=marker.baseline),
                    replace(
                        second,
                        text=" / " + second.text.strip(),
                        x0=x0,
                        x1=x0 + second.x1 - second.x0,
                        baseline=marker.baseline,
                    ),
                ]
            )
        ]
    return out


def split_table(table, segs: list) -> list:
    """Separate stacked tables that PyMuPDF joined because their columns align.

    The text between them is reported as a full-width row, but no rule runs
    down its left side as one does beside the real rows.
    """
    x0 = table.bbox[0]
    sides = [
        s for s in segs if abs(s[2] - s[0]) < 0.6 and abs((s[0] + s[2]) / 2 - x0) < 2
    ]

    def ruled(row) -> bool:
        middle = (row.bbox[1] + row.bbox[3]) / 2
        return any(min(s[1], s[3]) <= middle <= max(s[1], s[3]) for s in sides)

    rows = list(table.rows)
    if all(ruled(r) for r in rows) or not (ruled(rows[0]) and ruled(rows[-1])):
        return [table]
    parts: list[list] = [[]]
    for row in rows:
        if ruled(row) or sum(1 for c in row.cells if c) != 1:
            parts[-1].append(row)
        elif parts[-1]:
            parts.append([])
    if len(parts) == 1:
        return [table]
    split = []
    for part in parts:
        cells = [c for row in part for c in row.cells if c]
        split.append(
            SimpleNamespace(
                rows=part,
                cells=cells,
                bbox=(
                    min(c[0] for c in cells),
                    min(c[1] for c in cells),
                    max(c[2] for c in cells),
                    max(c[3] for c in cells),
                ),
                row_count=len(part),
                col_count=table.col_count,
            )
        )
    return split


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
    if len(boxes) == 1 and not any(
        re.fullmatch(r"Yes\s*No|Yes|No", r.text.strip()) for r in rows
    ):
        boxes = []  # a lone boxed number is a label, not a flowchart
    first = rows[0] if rows else None
    continued = first is not None and bool(
        CONTINUED.match(first.text) or (in_flow and not is_heading(first))
    )
    ends_in_flow = False
    if boxes or continued:
        start = body_top if continued else min(b.y0 for b in boxes) - 3
        headings = [r for r in rows if r.y0 > start + 2 and is_heading(r)]
        end = body_bottom
        if headings:
            end = headings[0].y0 - 1
            rules = [
                s
                for s in segs
                if abs(s[3] - s[1]) < 0.6
                and s[2] - s[0] > 40
                and end - 9 <= s[1] <= end + 1
            ]
            if rules:
                end = min(s[1] for s in rules) - 1
        else:
            ends_in_flow = True
        regions.append(
            Region("flow", fitz.Rect(left - 1, start, right + 1, end), page=page)
        )

    def free(rect) -> bool:
        return not any(overlaps(r.rect, rect) for r in regions)

    # 2. Ruled tables.
    try:
        tables = page.page.find_tables().tables
    except Exception:  # noqa: BLE001 - PyMuPDF occasionally fails on odd geometry
        tables = []
    for table in (part for found in tables for part in split_table(found, segs)):
        rect = fitz.Rect(table.bbox)
        if rect.width < 60 or table.row_count * table.col_count < 2 or not free(rect):
            continue
        words = " ".join(s.text for s in spans if centre_in(s, rect, 1)).split()
        codes = sum(
            1
            for w in words
            if re.fullmatch(r"[\d/.,()-]+|[A-Z]{0,2}\d{1,3}[A-Za-z]?", w)
        )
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
        if (
            all(straight_only(d) for d in members)
            and inner
            and any(len(r.text) > 25 for r in inner)
        ):
            boxes = extract_boxes(members, rows, segs)
            if boxes:
                for box_rect in boxes:
                    regions.append(Region("box", box_rect, drawings=members, page=page))
                continue
            if frame_of(rect, [s for d in members for s in segments(d)], rows):
                regions.append(
                    Region("box", fitz.Rect(rect), drawings=members, page=page)
                )
                continue
        if rect.width * rect.height < 40 and not inner:
            continue
        figure = Region("figure", fitz.Rect(rect), drawings=members, page=page)
        regions.append(figure)
        figures.append(figure)

    # 4. Labels on or just beside each figure.
    def in_other_region(row: Row) -> bool:
        return any(
            r.kind != "figure" and all(centre_in(s, r.rect, 2) for s in row.spans)
            for r in regions
        )

    def continues_prose(idx: int, row: Row) -> bool:
        """True if row looks like the wrapped tail of the prose line right above it."""
        if idx <= 0 or not row.text[:1].islower():
            return False
        prev = rows[idx - 1]
        dy = row.baseline - prev.baseline
        return (
            0 < dy <= 1.5 * max(row.size, prev.size)
            and abs(row.x0 - prev.x0) <= 3
            and len(prev.text) > 32
            and not re.search(r"[.:;?!)]$", prev.text)
        )

    claimed: set[int] = set()
    for figure in figures:
        art = fitz.Rect(figure.rect)
        for _ in range(2):
            for idx, row in enumerate(rows):
                if id(row) in claimed or is_heading(row) or in_other_region(row):
                    continue
                if continues_prose(idx, row):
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

    # Merge detached callout-box / arrow / caption-strip satellite fragments into their
    # neighbouring drawing when no body text row sits between them (e.g. ThinkPad 701C
    # Top System Board callout boxes floating 10-24 pt outside the board outline).
    def is_satellite(fig: Region) -> bool:
        return (
            min(fig.rect.width, fig.rect.height) <= 22.0
            and max(fig.rect.width, fig.rect.height) <= 180.0
        )

    unclaimed_rows = [
        r for r in rows if id(r) not in claimed and not in_other_region(r)
    ]
    sat_merged = True
    while sat_merged:
        sat_merged = False
        for sat in list(figures):
            if not is_satellite(sat):
                continue
            candidates = []
            for host in figures:
                if host is sat or is_satellite(host):
                    continue
                if host.rect.width < 50.0 or host.rect.height < 28.0:
                    continue
                d = gap(host.rect, sat.rect)
                if d > 26.0:
                    continue
                y_lo, y_hi = min(host.rect.y1, sat.rect.y1), max(
                    host.rect.y0, sat.rect.y0
                )
                if y_hi > y_lo and any(
                    y_lo - 1 <= (r.y0 + r.y1) / 2 <= y_hi + 1 for r in unclaimed_rows
                ):
                    continue
                candidates.append((d, host))
            if candidates:
                candidates.sort(key=lambda item: item[0])
                host = candidates[0][1]
                host.rect = union(host.rect, sat.rect)
                host.drawings += sat.drawings
                host.spans += sat.spans
                figures.remove(sat)
                regions.remove(sat)
                sat_merged = True
                break

    # 5. Rows inside tables, boxes and flowcharts belong to them; a box also
    #    takes the title set into its top edge.
    items: list = []
    for row in rows:
        if id(row) in claimed:
            continue
        owner = next(
            (
                r
                for r in regions
                if r.kind in ("flow", "table", "box")
                and all(centre_in(s, r.rect, 2) for s in row.spans)
            ),
            None,
        )
        if owner is None:
            owner = next(
                (
                    r
                    for r in regions
                    if r.kind == "box"
                    and overlaps(r.rect, row.rect)
                    and row.y0 < r.rect.y0 < row.y1
                ),
                None,
            )
        if owner is not None:
            owner.spans.extend(row.spans)
        else:
            items.append(row)
    for region in regions:
        if region.kind == "flow":
            region.drawings = [
                d for d in drawings if contains(region.rect, d["rect"], 0.5)
            ]
        items.append(region)
    items.sort(key=lambda item: (round(item.y0), item.x0))
    items = join_split_labels(items)
    for number, figure in enumerate(
        (i for i in items if isinstance(i, Region) and i.kind == "figure"), 1
    ):
        figure.index = number
    return Layout(page, items, ends_in_flow)
