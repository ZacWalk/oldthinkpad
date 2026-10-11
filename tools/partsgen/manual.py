"""Assemble a manual part (an HMM chapter or a whole manual) into sections.

Section boundaries come from the PDF bookmarks. Each bookmark is matched to
the heading it points at; when the heading text is missing (the bookmark
points at a figure page, say) a heading is synthesised from the bookmark.
Headings without a bookmark stay inside their section as minor headings.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher
import re

from . import blocks as B
from .layout import analyse
from .pdf import Document, TocEntry, document
from .sources import SKIP, Part

MODEL_TOKEN = re.compile(r"\b([3-7]\d{2})[A-Za-z]*\b")


def norm(text: str) -> str:
    text = text.lower().replace("&", " and ").replace("’", "'")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", text)).strip()


def slug(text: str) -> str:
    return (
        re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", text.lower())).strip("-")
        or "section"
    )


@dataclass
class Section:
    title: str
    depth: int
    page: int
    blocks: list = field(default_factory=list)
    children: list["Section"] = field(default_factory=list)
    anchor: str = ""
    last_page: int = 0

    def walk(self):
        yield self
        for child in self.children:
            yield from child.walk()


@dataclass
class ManualPart:
    part: Part
    doc: Document
    first: int
    last: int
    sections: list[Section]

    def walk(self):
        for section in self.sections:
            yield from section.walk()


def _chapter(doc: Document, title: str | None) -> tuple[int, int, int, list[TocEntry]]:
    """(first page, last page, base level, bookmarks inside) for a chapter title."""
    toc = doc.toc
    if title is None:
        base = min((e.level for e in toc), default=1) - 1
        return 1, doc.page_count, base, list(toc)
    want = norm(title)
    for i, entry in enumerate(toc):
        if norm(entry.title).startswith(want):
            last, end = doc.page_count, len(toc)
            for j in range(i + 1, len(toc)):
                if toc[j].level <= entry.level:
                    end = j
                    last = max(entry.page, toc[j].page - 1)
                    break
            return entry.page, last, entry.level, toc[i + 1 : end]
    raise KeyError(f"{doc.filename}: no bookmark starting {title!r}")


def _matches(heading: str, title: str) -> bool:
    a, b = norm(heading), norm(title)
    if not a or not b:
        return False
    if a == b:
        return True
    if (a.startswith(b) or b.startswith(a) or b in a) and min(len(a), len(b)) >= 6:
        return True  # "System (Rear View)" for the bookmark "Rear View"
    return SequenceMatcher(None, a, b).ratio() >= 0.85


def _wanted(title: str, part: Part, depth: int) -> bool:
    if any(re.search(pattern, title, re.I) for pattern in SKIP + part.skip):
        return False
    # Only whole model-specific sections are dropped from a shared chapter; a
    # single removal step titled for one model can carry steps the others need.
    if part.models and depth <= 2 and not re.search(r"all models", title, re.I):
        tokens = MODEL_TOKEN.findall(title)
        if tokens and not any(t.startswith(m) for t in tokens for m in part.models):
            return False
    return True


_LAYOUTS: dict[tuple[str, int, bool], object] = {}


def build_blocks(doc: Document, first: int, last: int) -> tuple[list, list[int]]:
    builder = B.Builder(doc.body_size, doc=doc)
    in_flow = False
    for number in range(first, last + 1):
        key = (doc.key, number, in_flow)
        if key not in _LAYOUTS:
            _LAYOUTS[key] = analyse(doc.page(number), in_flow)
        layout = _LAYOUTS[key]
        in_flow = layout.ends_in_flow
        for item in layout.items:
            builder.feed(item, number)
    blocks = builder.blocks
    return blocks, builder.origins


def build_part(part: Part) -> ManualPart:
    doc = document(part.pdf)
    first, last, base, marks = _chapter(doc, part.chapter)
    blocks, origins = build_blocks(doc, first, last)

    # Match each bookmark to its heading, in order, inserting any that is missing.
    entries: list[tuple[int, TocEntry]] = []  # (block index, bookmark)
    cursor = 0
    for mark in marks:
        found = None
        for i in range(cursor, len(blocks)):
            if origins[i] > mark.page + 1:
                break
            block = blocks[i]
            if (
                isinstance(block, B.Heading)
                and origins[i] >= mark.page
                and _matches(block.text, mark.title)
            ):
                found = i
                break
        if found is None:
            found = next(
                (i for i in range(cursor, len(blocks)) if origins[i] >= mark.page),
                len(blocks),
            )
            blocks.insert(
                found, B.Heading([B.Run(mark.title, True)], 11.0, mark.page, 0.0)
            )
            origins.insert(found, mark.page)
        else:
            # A long title can wrap onto a second heading line.
            heading = blocks[found]
            nxt = found + 1
            if (
                nxt < len(blocks)
                and isinstance(blocks[nxt], B.Heading)
                and len(norm(mark.title)) > len(norm(heading.text)) + 3
                and _matches(heading.text + " " + blocks[nxt].text, mark.title)
            ):
                wrapped = len(norm(heading.text + " " + blocks[nxt].text))
                heading.runs = [B.Run(mark.title, True)]
                # "TFT 1 (12J1600)" says more than its bookmark, so it stays.
                if wrapped <= len(norm(mark.title)) + 3:
                    del blocks[nxt]
                    del origins[nxt]
        blocks[found].level = mark.level - base
        entries.append((found, mark))
        cursor = found + 1

    # Split into sections and nest them by depth.
    starts = {i: mark for i, mark in entries}
    roots: list[Section] = []
    stack: list[Section] = []
    skipping_depth = None
    current: Section | None = None
    for i, block in enumerate(blocks):
        if i in starts:
            mark = starts[i]
            depth = mark.level - base
            title = block.text if len(block.text) >= len(mark.title) - 3 else mark.title
            if skipping_depth is not None and depth > skipping_depth:
                current = None
                continue
            skipping_depth = None
            if not _wanted(title, part, depth) or not _wanted(mark.title, part, depth):
                skipping_depth = depth
                current = None
                continue
            section = Section(
                title=re.sub(r"\s+", " ", title).strip(), depth=depth, page=origins[i]
            )
            while stack and stack[-1].depth >= depth:
                stack.pop()
            (stack[-1].children if stack else roots).append(section)
            stack.append(section)
            current = section
            continue
        if current is not None:
            current.blocks.append(block)
            current.last_page = max(current.last_page, origins[i])
    for section in (s for root in roots for s in root.walk()):
        section.last_page = max(section.last_page, section.page)
    _reunite_split_figures(roots)
    return ManualPart(part, doc, first, last, roots)


def _reunite_split_figures(sections: list[Section]) -> None:
    """Rejoin exploded diagrams separated from their parts table or removal key
    only by a child PDF bookmark (e.g. Parts Listing -> System Unit, or
    FRU Removals -> Exploded View)."""
    for section in sections:
        _reunite_split_figures(section.children)
        if not section.children:
            continue
        first_child = section.children[0]
        # Parent has only Figure(s) (+ optional Note/Para) while first child starts
        # with a PartsTable (after optional Box/Note/Para) and has no figure.
        if (
            section.blocks
            and any(isinstance(b, B.Figure) for b in section.blocks)
            and all(isinstance(b, (B.Figure, B.Note, B.Para)) for b in section.blocks)
            and first_child.blocks
            and not any(isinstance(b, B.Figure) for b in first_child.blocks)
        ):
            has_lead_parts = False
            for blk in first_child.blocks[:4]:
                if isinstance(blk, B.PartsTable):
                    has_lead_parts = True
                    break
                if not isinstance(blk, (B.Box, B.Note, B.Para)):
                    break
            if has_lead_parts:
                first_child.blocks = section.blocks + first_child.blocks
                section.blocks = []
                continue
        # Parent ends with a Legend (no Figure) and its sole child holds only Figure(s).
        if (
            len(section.children) == 1
            and section.blocks
            and isinstance(section.blocks[-1], B.Legend)
            and not any(isinstance(b, B.Figure) for b in section.blocks)
            and first_child.blocks
            and all(isinstance(b, B.Figure) for b in first_child.blocks)
            and not first_child.children
        ):
            cap = B.Heading(
                [B.Run(first_child.title, True)], 10.0, first_child.page, 0.0
            )
            section.blocks.append(cap)
            section.blocks.extend(first_child.blocks)
            section.last_page = max(section.last_page, first_child.last_page)
            section.children = []
