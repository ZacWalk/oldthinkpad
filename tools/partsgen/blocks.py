"""Build document blocks (paragraphs, lists, notes, tables...) from page layouts.

Nesting follows indentation, as in the printed manuals: a list item owns the
rows indented to its text, a note owns its hanging indent, and a row further
left closes them. Small-type rows that end in an IBM part number form a parts
table; everything else is flowing text.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import re

import fitz

from .layout import PART_NUMBER as FRU, Region, centre_in, is_heading
from .pdf import Row, Span, group_rows

TRAILING_FRU = re.compile(
    r"^(.*\S)(?<!P/N)(?<!FRU)(?<!of)(?<!see)\s+(\d{2}[A-Z]\d{4}|\d{7})\s*$"
)
NOTE_LABEL = re.compile(
    r"^(Notes?|Attention|Warning|Caution|CAUTION|DANGER|Danger|Important|IMPORTANT)\s*:?$"
)
BULLETS = {"•", "–", "−", "-", "—", "\u2022", "o"}
PARTS_TITLE = re.compile(r"\bparts?\b|\bFRU\b|\boptions?\b|\bkeyboards?\b", re.I)
NOT_PARTS = re.compile(
    r"remov|replac|code|symptom|check|index|notice|strategy|procedure", re.I
)
FOOTNOTE = re.compile(r"^(?:The|You|If|This|These)\b.{24,}")
COLUMN_HEADS = {
    "part",
    "parts",
    "part no.",
    "fru",
    "fru no.",
    "fru no",
    "p/n",
    "description",
    "fru p/n",
}
TOL = 2.5


@dataclass
class Run:
    text: str = ""
    bold: bool = False
    italic: bool = False
    callout: str | None = None


def runs_of(spans: list[Span]) -> list[Run]:
    runs: list[Run] = []
    previous = None
    for span in spans:
        spaced = previous is not None and span.x0 - previous.x1 > 1.2
        if span.callout:
            if spaced and runs and not runs[-1].callout:
                runs[-1].text = runs[-1].text.rstrip() + " "
            runs.append(Run(callout=span.callout))
        else:
            text = span.text
            if spaced or (runs and runs[-1].callout):
                text = " " + text.lstrip()
            if (
                runs
                and not runs[-1].callout
                and runs[-1].bold == span.bold
                and runs[-1].italic == span.italic
            ):
                runs[-1].text += text
            else:
                runs.append(Run(text, span.bold, span.italic))
        previous = span
    for run in runs:
        run.text = re.sub(r"\s+", " ", run.text)
    return runs


def plain(runs: list[Run]) -> str:
    return re.sub(
        r"\s+", " ", "".join(f"[{r.callout}]" if r.callout else r.text for r in runs)
    ).strip()


@dataclass
class Para:
    runs: list[Run]
    page: int
    x: float
    baseline: float
    size: float
    anchor: str = ""  # set for a run-in title such as "Checking the AC Adapter:"
    hang_x: float | None = (
        None  # second-column x for hanging-indent definitions ("SIMUL   Allows...")
    )

    def extend(
        self, row: Row, page: int, vocabulary: frozenset | set = frozenset()
    ) -> None:
        more = runs_of(row.spans)
        if self.runs and more:
            last = self.runs[-1]
            glue = " "
            if not last.callout and last.text.endswith(("-", "/")):
                glue = ""
                head = re.search(r"([A-Za-z]+)-$", last.text)
                tail = (
                    re.match(r"\s*([a-z]+)", more[0].text)
                    if not more[0].callout
                    else None
                )
                if (
                    head
                    and tail
                    and (head[1] + tail[1]).lower() in vocabulary
                    and f"{head[1]}-{tail[1]}".lower() not in vocabulary
                ):
                    last.text = last.text[
                        :-1
                    ]  # "pos-" + "sible": a line-end hyphenation
            if more[0].callout:
                more.insert(0, Run(glue))
            else:
                more[0].text = glue + more[0].text.lstrip()
            if (
                not last.callout
                and not more[0].callout
                and last.bold == more[0].bold
                and last.italic == more[0].italic
            ):
                last.text += more[0].text
                more = more[1:]
        self.runs.extend(more)
        self.page, self.x, self.baseline = page, row.x0, row.baseline

    @property
    def text(self) -> str:
        return plain(self.runs)


@dataclass
class Heading:
    runs: list[Run]
    size: float
    page: int
    y: float
    level: int = 0  # set when the heading is matched to a bookmark
    anchor: str = ""

    @property
    def text(self) -> str:
        return plain(self.runs)


@dataclass
class Container:
    indent: float
    blocks: list = field(default_factory=list)


@dataclass
class Item(Container):
    marker: str = ""


@dataclass
class Note(Container):
    label: str = ""
    kind: str = "note"
    label_x: float = 0.0


@dataclass
class Box(Container):
    title: list[Run] | None = None
    page: int = 0


@dataclass
class ListBlock:
    ordered: bool
    style: str
    marker_x: float
    items: list[Item] = field(default_factory=list)
    start: int = 1


@dataclass
class LegendEntry:
    callout: str
    runs: list[Run]


@dataclass
class Legend:
    x: float
    entries: list[LegendEntry] = field(default_factory=list)


@dataclass
class Cell:
    blocks: list
    colspan: int = 1
    header: bool = False
    rowspan: int = 1


@dataclass
class Table:
    rows: list[list[Cell]]
    header_rows: int
    page: int
    columns: int


@dataclass
class Figure:
    region: Region
    page: int
    src: str = ""  # set when the SVG is written
    width: float = 0.0
    height: float = 0.0


@dataclass
class Flow:
    region: Region
    page: int
    svg: str = ""


@dataclass
class PartRow:
    kind: str  # item, group or note
    runs: list[Run]
    index: str = ""
    frus: list[str] = field(default_factory=list)
    level: int = 0


@dataclass
class PartsTable:
    rows: list[PartRow]
    page: int


def _note_kind(label: str) -> str:
    label = label.lower()
    if label.startswith("danger"):
        return "danger"
    if label.startswith(("attention", "caution", "warning", "important")):
        return "caution"
    return "note"


def _split_marker(row: Row):
    """(kind, marker, content spans) for a row; kind is item, note, legend or text."""
    spans = row.spans
    first = spans[0]
    text = first.text.strip()
    if first.callout and len(spans) > 1:
        return "legend", first.callout, spans[1:]
    if first.bold and NOTE_LABEL.match(text):
        return "note", text, spans[1:]
    if len(spans) > 1 and (re.fullmatch(r"\d{1,2}\.|[a-z]\.", text) or text in BULLETS):
        return "item", text, spans[1:]
    m = re.match(r"(\d{1,2}\.|[•–−])\s+(?=\S)", first.text.lstrip())
    if m and not first.bold:
        lead = len(first.text) - len(first.text.lstrip())
        cut = lead + m.end()
        width = first.x1 - first.x0
        x = first.x0 + width * cut / max(1, len(first.text))
        rest = Span(**{**first.__dict__, "text": first.text[cut:], "x0": x})
        return "item", m.group(1), [rest] + spans[1:]
    return "text", "", spans


def _style(marker: str) -> tuple[bool, str]:
    if re.fullmatch(r"\d{1,2}\.", marker):
        return True, "1"
    if re.fullmatch(r"[a-z]\.", marker):
        return True, "a"
    return False, "dash" if marker in ("–", "−", "-", "—") else "disc"


class Builder:
    """Feed rows and regions in reading order; read `blocks` at the end.

    With a document, indents are compared after removing the mirrored
    odd/even page margin, so a list or paragraph can continue across a page.
    """

    def __init__(
        self,
        body_size: float,
        indent: float = -1e9,
        headings: bool = True,
        doc=None,
        vocabulary: frozenset | set = frozenset(),
        parts: bool = True,
    ):
        self.body = body_size
        self.root = Container(indent)
        self.stack: list[Container] = [self.root]
        self.para: Para | None = None
        self.entry: LegendEntry | None = None
        self.pending_note: Note | None = None
        self.small: list[tuple[Row, int]] = []
        self.headings = headings
        self.parts = parts  # False inside a table cell, which never holds a parts list
        self.doc = doc
        self.vocabulary = vocabulary or (
            doc.vocabulary if doc is not None else frozenset()
        )
        self._entry_row: Row | None = None
        self._entry_label_x: float = 0.0
        self._entry_page: int = 0
        self.origins: list[int] = []  # page of each top-level block
        self._page = 0
        self._shift = 0.0
        self.parts_context = False  # the last heading names a parts list
        self._in_toc = False  # inside a printed chapter table of contents

    @property
    def blocks(self) -> list:
        self._flush_small()
        self._sync(self._page)
        return self.root.blocks

    def _sync(self, page: int) -> None:
        """Record the page on which each top-level block started."""
        while len(self.origins) < len(self.root.blocks):
            self.origins.append(page)

    # -- feeding -----------------------------------------------------------
    def feed(self, item, page: int) -> None:
        self._page = page
        self._shift = self.doc.shift(page) if self.doc is not None else 0.0
        if isinstance(item, Row) and self._shift:
            item = Row(
                [
                    replace(s, x0=s.x0 - self._shift, x1=s.x1 - self._shift)
                    for s in item.spans
                ]
            )
        if isinstance(item, Row):
            if not is_heading(item) and self._parts_candidate(item):
                self.small.append((item, page))
                return
            self._flush_small()
            if is_heading(item):
                self.parts_context = bool(
                    PARTS_TITLE.search(item.text) and not NOT_PARTS.search(item.text)
                )
            self._row(item, page)
        else:
            self._flush_small()
            self._region(item, page)
        self._sync(page)

    def _parts_candidate(self, row: Row) -> bool:
        """Should this row wait to see whether it belongs to a parts table?"""
        if not self.parts:
            return False
        if row.size <= self.body - 0.6:
            return True  # small type: parts and code tables
        if self.small:
            return self.parts_context or _fru_column(row)
        return _fru_column(row) or (
            self.parts_context and (_index_row(row) or _index_header(row))
        )

    def _pop_to(self, x: float) -> None:
        while len(self.stack) > 1 and x < self.stack[-1].indent - TOL:
            self.stack.pop()

    def _close(self) -> None:
        self.para = None
        self.entry = None
        self.pending_note = None

    def _continues(self, row: Row, page: int) -> bool:
        para = self.para
        if para is None:
            return False
        if page != para.page:
            return (
                abs(row.x0 - para.x) <= 4
                and row.text[:1].islower()
                and not re.search(r"[.:;?!)]$", para.text)
            )
        dy = row.baseline - para.baseline
        if dy <= 0 or dy > 1.5 * max(row.size, para.size):
            return False
        top = self.stack[-1]
        if (
            isinstance(top, Note)
            and para in top.blocks
            and abs(row.x0 - top.label_x) <= 3
        ):
            return True  # a note whose second line returns under its label
        if para.hang_x is not None and abs(row.x0 - para.hang_x) <= 3:
            return True  # hanging-indent continuation ("SIMUL   Allows..." / "display on...")
        return abs(row.x0 - para.x) <= 3 or (
            para.x - 3 <= row.x0 <= para.x + 12
            and len(para.runs) == 1
            and self.stack[-1].indent - TOL <= row.x0
        )

    def _row(self, row: Row, page: int) -> None:
        if self.headings and is_heading(row):
            self._in_toc = False
            self.stack = [self.root]
            self._close()
            last = self.root.blocks[-1] if self.root.blocks else None
            if (
                isinstance(last, Heading)
                and last.page == page
                and abs(last.size - row.size) < 0.5
                and 0 < row.y0 - last.y <= 1.35 * row.size
                and not re.match(r"\d{4}\b", row.text)
            ):
                # The second line of a wrapped title ("Disassembling the ThinkPad" / "701C/701CS").
                last.runs += [Run(" ")] + runs_of(row.spans)
                last.y = row.y0
                return
            self.root.blocks.append(Heading(runs_of(row.spans), row.size, page, row.y0))
            return
        if re.search(r"(?:\.\s*){3,}\d+\s*$", row.text):
            self._in_toc = True
            self._close()
            return
        if self._in_toc:
            return
        kind, marker, content = _split_marker(row)
        if kind == "text":
            if self.entry is not None and self._entry_continues(row, page):
                self.entry.runs.append(Run(" "))
                self.entry.runs.extend(runs_of(row.spans))
                self._entry_row = row
                self._entry_page = page
                return
            if self._continues(row, page):
                self.para.extend(row, page, self.vocabulary)
                return
        note = self.pending_note
        if note is not None and kind == "text" and row.x0 >= note.label_x - TOL:
            note.indent = min(note.indent, row.x0)
        self.pending_note = None
        x = row.spans[0].x0
        self._pop_to(x)
        top = self.stack[-1]
        self.entry = None
        if kind == "item":
            ordered, style = _style(marker)
            current = top.blocks[-1] if top.blocks else None
            if not (
                isinstance(current, ListBlock)
                and abs(current.marker_x - x) <= 4
                and current.ordered == ordered
                and current.style == style
            ):
                start = int(marker[:-1]) if style == "1" else 1
                current = ListBlock(ordered, style, x, start=start)
                top.blocks.append(current)
            item = Item(indent=content[0].x0 if content else x + 10, marker=marker)
            current.items.append(item)
            self.stack.append(item)
            self._para(item, content, row, page)
        elif kind == "note":
            label_x = row.spans[0].x0
            note = Note(
                indent=content[0].x0 if content else label_x + 4,
                label=marker.rstrip(":"),
                kind=_note_kind(marker),
                label_x=label_x,
            )
            top.blocks.append(note)
            self.stack.append(note)
            if content:
                self._para(note, content, row, page)
            else:
                self.para = None
                self.pending_note = note
        elif kind == "legend":
            legend = (
                top.blocks[-1]
                if top.blocks and isinstance(top.blocks[-1], Legend)
                else None
            )
            if legend is None:
                legend = Legend(x)
                top.blocks.append(legend)
            self.entry = LegendEntry(marker, runs_of(content))
            self._entry_row = row
            self._entry_label_x = content[0].x0 if content else x + 15.0
            self._entry_page = page
            legend.entries.append(self.entry)
            self.para = None
        else:
            self._para(top, row.spans, row, page)

    def _entry_continues(self, row: Row, page: int) -> bool:
        last = self._entry_row
        if last is None:
            return False
        if page == self._entry_page:
            dy = row.baseline - last.baseline
            return (
                0 < dy <= 1.6 * max(row.size, last.size)
                and row.x0 >= self._entry_label_x - 3
            )
        if page == self._entry_page + 1:
            return row.x0 >= self._entry_label_x - 3
        return False

    def _para(self, owner: Container, spans: list[Span], row: Row, page: int) -> None:
        hang_x = (
            spans[1].x0 if len(spans) >= 2 and spans[1].x0 - spans[0].x1 >= 12 else None
        )
        para = Para(
            runs_of(spans),
            page,
            spans[0].x0 if spans else row.x0,
            row.baseline,
            row.size,
            hang_x=hang_x,
        )
        owner.blocks.append(para)
        self.para = para

    def _region(self, region: Region, page: int) -> None:
        self._in_toc = False
        self._close()
        self._pop_to(region.x0 - self._shift + 8)
        while len(self.stack) > 1 and isinstance(self.stack[-1], Note):
            self.stack.pop()  # notes hold text; a drawing or table after one is back in the flow
        top = self.stack[-1]
        if region.kind == "table":
            block = build_table(region, page, self.body, self.vocabulary)
        elif region.kind == "box":
            block = build_box(region, page, self.body, self.vocabulary)
        elif region.kind == "flow":
            block = Flow(region, page)
        else:
            block = Figure(region, page)
        top.blocks.append(block)

    # -- parts tables --------------------------------------------------------
    def _flush_small(self) -> None:
        rows, self.small = self.small, []
        if not rows:
            return
        if sum(1 for row, _ in rows if _fru_span(row)) >= 1 and _looks_like_parts(rows):
            self._close()
            self.stack = [self.root]  # a parts list is never inside a step or note
            table = build_parts(rows)
            if self.root.blocks and isinstance(self.root.blocks[-1], PartsTable):
                self.root.blocks[-1].rows.extend(table.rows)
            else:
                self.root.blocks.append(table)
            self._sync(rows[0][1])
            return
        for row, page in rows:
            self._row(row, page)
            self._sync(page)


def _fru_span(row: Row) -> Span | None:
    last = row.spans[-1]
    return last if FRU.match(last.text.strip()) else None


def _fru_column(row: Row) -> bool:
    """A part number set apart in its own column, not one mentioned in a sentence."""
    return (
        len(row.spans) >= 2
        and _fru_span(row) is not None
        and row.spans[-1].x0 - row.spans[-2].x1 > 15
    )


def _index_row(row: Row) -> bool:
    first = row.spans[0]
    return (
        len(row.spans) >= 2
        and first.bold
        and re.fullmatch(r"\d{1,3}[a-z]?", first.text.strip()) is not None
    )


def _index_header(row: Row) -> bool:
    return row.bold and (
        row.text.split()[0] == "Index" or row.text.startswith("Ref. No.")
    )


def _looks_like_parts(rows: list[tuple[Row, int]]) -> bool:
    frus = [row for row, _ in rows if _fru_span(row)]
    return len(frus) >= 2 or (len(frus) == 1 and len(rows) <= 4)


def _wraps(above: str, label: str, numbered: bool) -> bool:
    """Is a parts-list line the second half of the description above it?"""
    if above.count("(") > above.count(")") or label.startswith("and "):
        return True
    return above.endswith(",") and not numbered


def build_parts(rows: list[tuple[Row, int]]) -> PartsTable:
    """Index / description / FRU rows.

    The FRU column sometimes drifts a line away from its description, so a
    part number goes to the description written just before it in the content
    stream when that description has no number of its own.
    """
    items: list[PartRow] = []
    by_seq: dict[int, PartRow] = {}  # last description span -> its row
    desc_x = None
    previous: tuple[Row, PartRow] | None = None
    page = rows[0][1]

    def place(number: Span, own: PartRow | None) -> None:
        owner = by_seq.get(number.seq - 1)
        if owner is not None and owner is not own and not owner.frus:
            owner.frus.append(number.text.strip())
        elif own is not None:
            own.frus.append(number.text.strip())
        else:
            above = next(
                (p for p in reversed(items) if p.kind == "item" and not p.frus), None
            )
            if above is not None:
                above.frus.append(number.text.strip())
            else:
                items.append(PartRow("item", [], frus=[number.text.strip()]))

    for row, _ in rows:
        spans = list(row.spans)
        text = row.text.strip()
        if row.bold and text.split()[0] == "Index" and len(spans) <= 3:
            rest = text[5:].strip()
            if rest and rest.lower() not in COLUMN_HEADS:
                items.append(PartRow("group", [Run(rest, True)]))
            previous = None
            continue
        numbers: list[Span] = []
        while (
            spans
            and FRU.match(spans[-1].text.strip())
            and (len(spans) == 1 or spans[-1].x0 > spans[-2].x1 + 4)
        ):
            numbers.insert(0, spans.pop())
        if not spans:
            for number in numbers:
                place(number, None)
            continue
        while m := TRAILING_FRU.match(spans[-1].text):
            # A long description runs up to its number with no column gap.
            numbers.insert(0, replace(spans[-1], text=m[2]))
            spans[-1] = replace(spans[-1], text=m[1])
        if numbers and len(spans) > 1 and FRU.match(spans[-1].text.strip()):
            numbers.insert(0, spans.pop())  # "74H0617 74H0617 74H0617"
        if len(spans) > 1 and spans[-1].text.strip() == "—":
            spans.pop()  # a part with no number of its own
        index = ""
        if re.fullmatch(r"\d{1,3}[a-z]?", spans[0].text.strip()) and len(spans) > 1:
            index = spans.pop(0).text.strip()
        runs = runs_of(spans)
        label = plain(runs)
        if (
            previous is not None
            and previous[1].kind == "item"
            and not index
            and not row.bold
            and _wraps(plain(previous[1].runs), label, bool(numbers))
            and not (numbers and previous[1].frus)
            and 0 < row.baseline - previous[0].baseline <= 1.6 * row.size
        ):
            # "Bangladesh, Pakistan," / "South Africa, Sri Lanka"
            previous[1].runs.extend([Run(" ")] + runs)
            by_seq[spans[-1].seq] = previous[1]
            for number in numbers:
                place(number, previous[1])
            previous = (row, previous[1])
            continue
        if (
            previous is not None
            and previous[1].kind == "note"
            and not index
            and not numbers
            and 0 < row.baseline - previous[0].baseline <= 1.6 * row.size
        ):
            previous[1].runs.extend([Run(" ")] + runs)
            previous = (row, previous[1])
            continue
        if not numbers and row.bold and not index:
            part = PartRow("group", runs)
        elif re.match(r"^Notes?:", label):
            part = PartRow("note", runs)
        elif index and not numbers and FOOTNOTE.match(label):
            part = PartRow("note", [Run(index + " ")] + runs)
        else:
            first_span = spans[0]
            lead = len(first_span.text) - len(first_span.text.lstrip())
            x = first_span.x0 + (first_span.x1 - first_span.x0) * lead / max(
                1, len(first_span.text)
            )
            if index and (desc_x is None or x < desc_x):
                desc_x = x
            part = PartRow("item", runs, index=index)
            part.level = 1 if desc_x is not None and x > desc_x + 2 and not index else 0
        items.append(part)
        if part.kind == "item":
            by_seq[spans[-1].seq] = part
        for number in numbers:
            place(number, part)
        previous = (row, part)
    return PartsTable(items, page)


def build_table(
    region: Region, page: int, body: float, vocabulary: frozenset | set = frozenset()
) -> Table:
    table = region.table
    cells = [c for c in table.cells if c]
    xs = sorted({round(c[0], 1) for c in cells} | {round(c[2], 1) for c in cells})
    # Cluster near-identical x boundaries (within 1.5 pt) to avoid phantom slivers.
    col_xs: list[float] = []
    for x in xs:
        if not col_xs or x - col_xs[-1] > 1.5:
            col_xs.append(x)
    columns = max(1, len(col_xs) - 1)
    row_y0s = [round(r.bbox[1], 1) for r in table.rows]
    out_rows: list[list[Cell]] = []
    used: set[int] = set()
    # Track grid slots occupied by earlier cells' rowspan so continuation None cells stay aligned.
    covered: set[tuple[int, int]] = set()
    for r_idx, row in enumerate(table.rows):
        out = []
        col_cursor = 0
        for raw_idx, c in enumerate(row.cells):
            if c is None:
                # PyMuPDF sets None for both covered rowspan/colspan slots and genuinely empty cells.
                if (r_idx, raw_idx) not in covered and raw_idx >= col_cursor:
                    out.append(Cell([], 1))
                    col_cursor = raw_idx + 1
                continue
            rect = fitz.Rect(c)
            # Determine starting column index and horizontal span from clustered column lines.
            start_col = min(range(columns), key=lambda k: abs(col_xs[k] - rect.x0))
            while col_cursor < start_col:
                if (r_idx, col_cursor) not in covered:
                    out.append(Cell([], 1))
                col_cursor += 1
            span_cols = max(
                1, sum(1 for x in col_xs if rect.x0 + 1.5 < x < rect.x1 - 1.5) + 1
            )
            span_rows = 1
            for future_r in range(r_idx + 1, len(row_y0s)):
                if row_y0s[future_r] < rect.y1 - 2.0:
                    span_rows += 1
                else:
                    break
            for dr in range(span_rows):
                for dc in range(span_cols):
                    if dr > 0 or dc > 0:
                        covered.add((r_idx + dr, start_col + dc))
            spans = [
                s for s in region.spans if id(s) not in used and centre_in(s, rect, 0.5)
            ]
            used.update(id(s) for s in spans)
            sub = Builder(
                body, indent=rect.x0, headings=False, vocabulary=vocabulary, parts=False
            )
            for r in group_rows(spans):
                sub.feed(r, page)
            out.append(Cell(sub.blocks, span_cols, rowspan=span_rows))
            col_cursor = start_col + span_cols
        if out:
            out_rows.append(out)
    header = 0
    if out_rows and len(out_rows) > 1:
        first = out_rows[0]
        texts = [_cell_runs(c) for c in first]
        if all(
            runs and all(r.bold or r.callout for r in runs) for runs in texts if runs
        ) and any(texts):
            header = 1
            for c in first:
                c.header = True
    return Table(out_rows, header, page, columns)


def _cell_runs(cell: Cell) -> list[Run]:
    runs = []
    for block in cell.blocks:
        if isinstance(block, Para):
            runs.extend(r for r in block.runs if r.text.strip() or r.callout)
        else:
            return [Run("x")]
    return runs


def build_box(
    region: Region, page: int, body: float, vocabulary: frozenset | set = frozenset()
) -> Box:
    rows = group_rows(region.spans)
    title = None
    if rows and rows[0].y0 < region.rect.y0 + 2 and rows[0].bold:
        title = runs_of(rows[0].spans)
        rows = rows[1:]
    sub = Builder(body, indent=region.x0, headings=False, vocabulary=vocabulary)
    for row in rows:
        sub.feed(row, page)
    return Box(indent=region.x0, blocks=sub.blocks, title=title, page=page)
