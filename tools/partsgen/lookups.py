"""Rows for the site-wide FRU and error-code lookups (web/data/*.csv)."""

from __future__ import annotations

import re

from . import blocks as B
from .manual import ManualPart

FRU_COLUMNS = ["number", "machine", "section", "heading", "description"]
POST_COLUMNS = ["pattern", "mt", "section", "kind", "scope", "entry", "pdf", "page"]

CODE_SECTIONS = (
    (r"PC-Doctor", "PC-Doctor"),
    (r"PQA", "PQA"),
    (r"Diagnostic Error Codes", "Diagnostics"),
    (r"Numeric Error Codes", "POST"),
    (r"FRU Codes", "FRU code"),
    # Volume 1 keeps its POST codes in the index itself, among the symptoms.
    (r"Symptom-to-FRU", "POST"),
)


def _walk(blocks: list):
    for block in blocks:
        yield block
        if isinstance(block, B.ListBlock):
            for item in block.items:
                yield from _walk(item.blocks)
        elif isinstance(block, (B.Note, B.Box)):
            yield from _walk(block.blocks)


def _cell_text(cell: B.Cell) -> str:
    parts = []
    for block in _walk(cell.blocks):
        if isinstance(block, B.Para):
            parts.append(block.text)
    return "; ".join(p for p in parts if p)


def fru_rows(mt: str, parts: list[ManualPart]) -> list[dict]:
    rows = []
    for part in parts:
        for section in part.walk():
            for block in _walk(section.blocks):
                if isinstance(block, B.PartsTable):
                    parent = ""
                    for row in block.rows:
                        if row.kind != "item":
                            continue
                        text = B.plain(row.runs)
                        if row.index or not row.level:
                            parent = text
                        description = (
                            text
                            if (row.index or not row.level or not parent)
                            else f"{parent} – {text}"
                        )
                        for number in row.frus:
                            rows.append(
                                dict(
                                    number=number,
                                    machine=mt,
                                    section=section.anchor,
                                    heading=section.title,
                                    description=description or parent,
                                )
                            )
                elif isinstance(block, B.Table):
                    for cells in block.rows[block.header_rows :]:
                        texts = [_cell_text(c) for c in cells]
                        numbers = [t for t in texts if B.FRU.match(t)]
                        if not numbers:
                            continue
                        words = [
                            t
                            for t in texts
                            if t
                            and not B.FRU.match(t)
                            and not re.fullmatch(r"\d{1,3}", t)
                        ]
                        for number in numbers:
                            rows.append(
                                dict(
                                    number=number,
                                    machine=mt,
                                    section=section.anchor,
                                    heading=section.title,
                                    description=" – ".join(words),
                                )
                            )
    return rows


def code_patterns(text: str) -> list[str]:
    """IBM code notation at the start of a table cell: "191XX", "0001 XX XX", "201–203"."""
    # A drive capacity after each code separates them: "0 210XX XA (60MB) 0 210XX XB (80MB)".
    text = re.sub(r"\(\d+\s*[MG]B\)", ",", text)
    # The description starts at a bracket, a word or a spaced dash: "200006 - Hard Drive Error".
    head = re.split(
        r"\(|\b[a-z]{3,}|:|\s[–-]\s+(?!or\b)(?=[A-Za-z]{2,})", text, maxsplit=1
    )[0]
    head = re.sub(
        r"(?<=[0-9A-FX])\s+(?=(?:[0-9A-FX]{2}|X[A-JU])\b)", "", head
    )  # "0001 XX XX"
    head = re.sub(r"\s*[–-]\s*", "–", head)
    out = []
    for piece in re.split(r"[,;\s]+|\bor\b|\band\b", head):
        m = re.fullmatch(r"(I?\d[0-9A-FX]*)–(I?\d[0-9A-FX]*)", piece)
        if m and len(m[1]) == len(m[2]):
            out.append(f"{m[1]}..{m[2]}")
        elif re.fullmatch(r"I?\d(?:[0-9A-FX]{1,9}|[0-9A-FX]{4,7}X[G-JU])", piece):
            out.append(piece)
    return out


def post_rows(mt: str, parts: list[ManualPart]) -> list[dict]:
    rows = []
    for part in parts:
        scope = part.part.label if len(parts) > 1 else ""
        for section in part.walk():
            kind = next(
                (
                    k
                    for pattern, k in CODE_SECTIONS
                    if re.search(pattern, section.title, re.I)
                ),
                None,
            )
            if kind is None:
                continue
            for block in _walk(section.blocks):
                if not isinstance(block, B.Table):
                    continue
                for cells in block.rows[block.header_rows :]:
                    if len(cells) < 2:
                        continue
                    code = _cell_text(cells[0])
                    action = _cell_text(cells[1])
                    entry = f"{code} → {action}" if action else code
                    for pattern in code_patterns(code):
                        rows.append(
                            dict(
                                pattern=pattern,
                                mt=mt,
                                section=section.anchor,
                                kind=kind,
                                scope=scope,
                                entry=entry[:240],
                                pdf="",
                                page="",
                            )
                        )
    return rows
