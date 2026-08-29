"""The specifications table, one column per variant: from golden.csv, or for a
machine golden.csv does not cover, from the Product Overview tables of its manual."""

from __future__ import annotations

import csv
from html import escape
from pathlib import Path
import re

from . import blocks as B

GOLDEN = Path(__file__).resolve().parents[2] / "golden.csv"
OVERVIEW = re.compile(r"Product Overview(?: \((?P<variant>[^)]+)\))?", re.I)

FIELDS = (
    ("Released", "release_date"),
    ("Processor", "cpu"),
    ("Chipset", "chipset"),
    ("Bus", "bus_architecture"),
    ("Memory", "ram"),
    ("CMOS RAM", "cmos_ram"),
    ("Storage", "storage"),
    ("Display", "display"),
    ("Graphics", "graphics"),
    ("Audio", "audio"),
    ("Main battery", "main_battery"),
    ("CMOS battery", "cmos_battery"),
    ("Power connector", "power_supply"),
    ("Media drives", "media_drives"),
    ("PC Card slots", "pc_cards"),
    ("Networking", "networking"),
    ("Ports", "other_io"),
    ("BIOS", "bios"),
    ("Pointing device", "pointing_device"),
)


def load(types: tuple[str, ...], path: Path = GOLDEN) -> list[dict]:
    """golden.csv rows for any of the machine types, in file order."""
    with path.open(encoding="utf-8", newline="") as handle:
        return [row for row in csv.DictReader(handle)
                if set((row["machine_type"] or "").split(";")) & set(types)]


def _value(text: str) -> str:
    items = [escape(part.strip()) for part in text.split(" | ") if part.strip()]
    if len(items) > 1:
        return "<ul>" + "".join(f"<li>{item}</li>" for item in items) + "</ul>"
    return items[0] if items else "—"


def matrix(rows: list[dict], fields: tuple[tuple[str, str], ...] = FIELDS) -> str:
    """The spec-matrix table; adjacent variants with the same value share a cell."""
    variants = [row for row in rows if any(row.get(column) for _, column in fields)]
    if not variants:
        return ""
    head = "".join(f'<th scope="col">{escape(row["variant"])}</th>' for row in variants)
    body = []
    for label, column in fields:
        values = [(row.get(column) or "").strip() for row in variants]
        if not any(values):
            continue
        cells, i = [], 0
        while i < len(values):
            j = i
            while j + 1 < len(values) and values[j + 1] == values[i]:
                j += 1
            span = j - i + 1
            attrs = f' colspan="{span}" class="spec-common"' if span > 1 else ""
            cells.append(f"<td{attrs}>{_value(values[i])}</td>")
            i = j + 1
        body.append(f'<tr><th scope="row">{label}</th>{"".join(cells)}</tr>')
    return ('<div class="table-scroll"><table class="data-table spec-matrix">'
            f'<caption>Specifications by variant</caption><thead><tr><th scope="col">Specification</th>{head}'
            f'</tr></thead><tbody>{"".join(body)}</tbody></table></div>')


def _cell_items(cell: B.Cell) -> list[str]:
    items: list[str] = []
    for block in cell.blocks:
        if isinstance(block, B.Para):
            items.append(block.text)
        elif isinstance(block, B.ListBlock):
            items += [" ".join(b.text for b in item.blocks if isinstance(b, B.Para)) for item in block.items]
    return [item for item in items if item]


def overview(parts, name: str) -> tuple[list[dict], tuple[tuple[str, str], ...]]:
    """Variant rows and fields from the manual's Feature | Description overview tables;
    "Product Overview (P75)" names its variant, otherwise it is the machine."""
    rows, fields = [], {}
    for part in parts:
        for section in part.walk():
            match = OVERVIEW.fullmatch(section.title.strip())
            table = next((b for b in section.blocks if isinstance(b, B.Table)), None)
            if not match or not table or table.header_rows != 1 or \
                    [" ".join(_cell_items(c)).lower() for c in table.rows[0]] != ["feature", "description"]:
                continue
            row = {"variant": match["variant"] or name}
            for cells in table.rows[1:]:
                label = " ".join(_cell_items(cells[0])) if len(cells) == 2 else ""
                items = _cell_items(cells[1]) if label else []
                if items:
                    row[label] = " | ".join(items)
                    fields.setdefault(label, label)
            rows.append(row)
    return rows, tuple(fields.items())


def model_codes(rows: list[dict], types: tuple[str, ...]) -> str:
    """IBM type-model numbers per variant, folded away under a summary."""
    lines, total = [], set()
    for row in rows:
        codes = [c.strip() for c in (row.get("ibm_model_codes") or "").split(";")
                 if c.strip() and not c.strip().endswith("-ALL")]
        if codes:
            total.update(codes)
            lines.append(f'<tr><th scope="row">{escape(row["variant"])}</th><td>{escape(", ".join(codes))}</td></tr>')
    if not lines:
        return ""
    noun = "model" if len(total) == 1 else "models"
    return ('<details class="model-codes"><summary>IBM model codes &mdash; '
            f'{len(total)} {noun} of machine type {escape(" / ".join(types))}</summary>'
            '<div class="table-scroll"><table class="data-table"><thead><tr><th scope="col">Variant</th>'
            f'<th scope="col">Model codes</th></tr></thead><tbody>{"".join(lines)}</tbody></table></div></details>')
