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


# Keyboards, power cords and modems are listed by language or country alone;
# those rows need the title of their list to mean anything in a lookup.
LOCALE = re.compile(
    r"(?:(?:U\.?\s?S\.?A?\.?|U\.?\s?K\.?|E\.?M\.?E\.?A\.?|A/P|ISO|New|Latin|South|North|Hong|Sri|Saudi|"
    r"Speaking|World|Black|White|English|America|Canada|United|Kingdom|States|Kong|Lanka|"
    r"Africa|Zealand|Asia|Pacific|Europe|Middle|East|and|or|other|all|countries|"
    r"Argentina|Australian?|Austrian?|Bahrain|Bangladesh|Belg(?:ium|ian)|Bolivia|Brazil(?:ian)?|"
    r"Bulgarian?|Burma|Canadian|Chile|China|Chinese|Colombia|Croatian?|C[zh]ech|Danish|"
    r"Denmark|Dutch|Egypt|Ethiopia|Finland|Finnish|Flemish|France|French|German|Germany|"
    r"Greece|Greek|Hebrew|Hungarian|Hungary|Iceland|Icelandic|India|Indonesia|Iran|Ireland|Israel|"
    r"Italian|Italy|Japan|Japanese|Jordan|Korean?|Kuwait|Lebanon|Libya|Liechtenstein|"
    r"Luxembourg|Malaysia|Mexico|Netherlands|Nigeria|Norway|Norwegian|Pakistan|Paraguay|"
    r"Peru|Philippines|Poland|Polish|Portugal|Portuguese|Republic|Romanian?|Russian?|"
    r"Singapore|Slovak(?:ian?)?|Slovenian?|Spain|Spanish|Sweden|Swedish|Swiss|"
    r"Switzerland|Taiwan(?:ese)?|Thai(?:land)?|Turkey|Turkish|Uruguay|Venezuela|Yugoslavia|Arabic|"
    r"American|Arabia|Abu|Dhabi|Albania|Antigua|Brunei|Dubai|Fiji|Kenya|Macao|Oman|Qatar|"
    r"People.s|of|PRC|including)[\s,/&().\d-]*)+",
    re.I,
)
PER_COUNTRY = re.compile(r"cord|key(?:board|pad)|modem|DAA|PSTN", re.I)
COLUMN_TITLE = re.compile(
    r"\b(?:FRU|P/N)\b|^Country|^Nomenclature|^Notes?\b|^Warning|^\d+/\d+W|^\d-Prong"
)


def _title(text: str) -> str:
    """The text as a parts-list title, or "" for column heads and sentences."""
    text = re.sub(r"^For (?=\d-pin)", "", text.strip().rstrip(":"))
    if not text or len(text) > 60 or text.endswith(".") or COLUMN_TITLE.search(text):
        return ""
    return text


def fru_rows(mt: str, parts: list[ManualPart]) -> list[dict]:
    rows = []
    for part in parts:
        for section in part.walk():
            caption = _title(section.title)
            for block in _walk(section.blocks):
                if isinstance(block, (B.Para, B.Heading)):
                    caption = _title(B.plain(block.runs)) or caption
                elif isinstance(block, B.PartsTable):
                    parent = ""
                    title = caption
                    for row in block.rows:
                        text = B.plain(row.runs)
                        if row.kind == "group" and _title(text):
                            title, parent = _title(text), ""
                        if row.kind != "item":
                            continue
                        locale = LOCALE.fullmatch(text) is not None
                        if locale and (
                            PER_COUNTRY.search(title)
                            if row.index
                            else not row.level or not parent
                        ):
                            text = f"{title} – {text}"
                        elif row.index or not row.level:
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
                    caption = title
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
                        if words and LOCALE.fullmatch(words[0]):
                            if PER_COUNTRY.search(caption):
                                words.insert(0, caption)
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
