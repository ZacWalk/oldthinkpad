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
    ("Audio / DSP card", "audio_card"),
    ("Video features", "video_card"),
    ("Main battery", "main_battery"),
    ("CMOS battery", "cmos_battery"),
    ("Power connector", "power_supply"),
    ("AC adapter", "ac_adapter"),
    ("Media drives", "media_drives"),
    ("PC Card slots", "pc_cards"),
    ("Networking", "networking"),
    ("Infrared", "infrared"),
    ("Ports", "other_io"),
    ("Docking / MultiPort", "dock_port"),
    ("Keyboard", "keyboard"),
    ("BIOS", "bios"),
    ("Pointing device", "pointing_device"),
)

# Maps normalized IBM Product Overview "Feature" labels to canonical FIELDS keys.
_FEATURE_PATTERNS: tuple[tuple[re.Pattern, str, bool], ...] = (
    (re.compile(r"^cmos\s+ram\b", re.I), "cmos_ram", False),
    (re.compile(r"^bus\s+architecture\b", re.I), "bus_architecture", False),
    (re.compile(r"^processor\b", re.I), "cpu", False),
    (re.compile(r"^memory\b", re.I), "ram", False),
    (re.compile(r"^hard\s+(?:disk\s+)?drive\b", re.I), "storage", False),
    (re.compile(r"^(?:vga|svga)?\s*video\b|^lcd\b", re.I), "display", False),
    (
        re.compile(r"^(?:diskette\s+drive|(?:optional\s+)?cd-rom)\b", re.I),
        "media_drives",
        False,
    ),
    (re.compile(r"^(?:pcmcia|pc\s+card)\b", re.I), "pc_cards", False),
    (re.compile(r"^internal\s+modem\b", re.I), "networking", False),
    (re.compile(r"^i/o\s+ports?\b", re.I), "other_io", False),
    (re.compile(r"^(?:audio(?:\s+subsystem|\s+function)?)$", re.I), "audio", False),
    (re.compile(r"^(?:infrared|ir)\b", re.I), "infrared", True),
    (re.compile(r"^ac\s+adapter\b", re.I), "ac_adapter", True),
    (re.compile(r"^keyboard\b", re.I), "keyboard", True),
    (re.compile(r"^(?:enhanced|super)\s+video\s+card\b", re.I), "video_card", True),
    (re.compile(r"^(?:dsp|ess|audio)\s+card\b", re.I), "audio_card", True),
    (re.compile(r"^thinkpad\s+multiport\b", re.I), "dock_port", True),
)

_MODEL_CODE = re.compile(
    r"\b(?:[2-9]\d{2}[A-Za-z]{0,4}|[NP]\d{2}(?:\s*(?:SX|SL|SLC))?)\b"
)
_SUFFIX_ONLY = re.compile(
    r"^(?:C|CD|CDV|CE|CS|CSD|CSE|CV|CX|D|E|ED|EL|ELD|L|LD|P|PE|X|XD|XL|Z|SX|SL|SLC)$",
    re.I,
)


def _clean_text(text: str) -> str:
    """Clean IBM SCRIPT/VS footnote stars, lost symbol glyphs, and unit casing from overview cells."""
    text = text.replace("&mwave.", "Mwave").replace("**", "")
    text = re.sub(r"(\d+)\ufffd(\d+)", r"\1×\2", text)
    text = re.sub(r"(\d+)\ufffd([Ww]att)", r"\1-\2", text)
    text = re.sub(r"\b(Intel|Pentium)\ufffd", r"\1®", text)
    text = re.sub(r"\bMMX\ufffd", "MMX™", text)
    text = text.replace("\ufffd", "")
    text = re.sub(r"\b(\d+)\s*Bytes\b", r"\1 bytes", text)
    text = re.sub(r"\b(\d+)\s*(?:kilobytes|Kbytes)\b", r"\1 KB", text, flags=re.I)
    return re.sub(r"\s+", " ", text).strip()


def _is_spec_table(table: B.Table) -> bool:
    return (
        table.header_rows == 1
        and len(table.rows) > 1
        and [" ".join(_cell_items(c)).lower() for c in table.rows[0]]
        == ["feature", "description"]
    )


def _expand_tokens(text: str) -> list[str]:
    """Expand model lists like '365C, CD, CS, CSD' or '760E or 760ED' into model tokens."""
    tokens: list[str] = []
    last_prefix = ""
    for part in re.split(r"[,/&]|\bor\b", text, flags=re.I):
        piece = part.strip(" ()")
        if not piece:
            continue
        found = _MODEL_CODE.findall(piece)
        if found:
            for tok in found:
                tokens.append(tok)
                m = re.match(r"^(\d{3})", tok)
                if m:
                    last_prefix = m.group(1)
        elif last_prefix and _SUFFIX_ONLY.fullmatch(piece):
            tokens.append(last_prefix + piece)
    return tokens


def _match_variants(rows: list[dict], tokens: list[str]) -> list[dict]:
    if not tokens:
        return list(rows)
    hits = []
    for row in rows:
        variant = row.get("variant", "")
        for tok in tokens:
            if tok.lower().endswith("x") and len(tok) == 4 and tok[:3].isdigit():
                pat = rf"\b{re.escape(tok[:3])}[a-z]*\b"
            else:
                pat = rf"\b{re.escape(tok)}\b"
            if re.search(pat, variant, re.I):
                hits.append(row)
                break
    return hits


def _feature_target(raw_label: str) -> tuple[str | None, list[str]]:
    """Map an IBM Feature cell label to (canonical_field, inline_model_tokens)."""
    clean = _clean_text(raw_label)
    inline_tokens: list[str] = []
    # Check parenthetical model qualifiers like "(700, 700C)", "( 765D )", "(720, 720C only)".
    for m in re.finditer(r"\(([^)]+)\)", clean):
        toks = _expand_tokens(m.group(1))
        if toks:
            inline_tokens.extend(toks)
    base = re.sub(r"\s*\([^)]*\)", "", clean).strip()
    for pattern, field_key, _ in _FEATURE_PATTERNS:
        if pattern.search(base):
            return field_key, inline_tokens
    return None, inline_tokens


def _split_inline_variant_items(
    items: list[str], rows: list[dict]
) -> list[tuple[list[str], list[str]]]:
    """If a cell lists per-model sub-groups (e.g. ['760CD', 'Video accelerator', ...]),
    return [(model_tokens, clean_items), ...]; otherwise [([], clean_items)]."""
    groups: list[tuple[list[str], list[str]]] = []
    cur_tokens: list[str] = []
    cur_items: list[str] = []
    matched_any = False
    for raw in items:
        item = _clean_text(raw)
        if not item:
            continue
        # Standalone short model-only line like "760CD", "560E", or "760ED (enhanced model)".
        head = re.sub(r"\s*\([^)]*\)\s*$", "", item).strip()
        if (
            len(head) <= 18
            and _expand_tokens(head)
            and re.fullmatch(
                r"(?:Models?\s+)?(?:[2-9]\d{2}[A-Za-z]{0,4}(?:\s*[,/&]\s*|\s+or\s+)?)+",
                head,
                re.I,
            )
        ):
            toks = _expand_tokens(head)
            if _match_variants(rows, toks):
                if cur_items:
                    groups.append((cur_tokens, cur_items))
                cur_tokens, cur_items = toks, []
                matched_any = True
                continue
        cur_items.append(item)
    if cur_items:
        groups.append((cur_tokens, cur_items))
    return (
        groups
        if matched_any
        else [([], [_clean_text(x) for x in items if _clean_text(x)])]
    )


def _iter_overview_tables(parts):
    """Yield (section, part, table, scope_tokens) for every Feature|Description overview table."""

    def walk_overviews(sections, part, part_tokens):
        for section in sections:
            if OVERVIEW.match(section.title.strip()):
                sec_tokens = _expand_tokens(section.title)
                for node in section.walk():
                    node_tokens = (
                        _expand_tokens(node.title) if node is not section else []
                    )
                    scope = node_tokens or sec_tokens or part_tokens
                    for blk in node.blocks:
                        if isinstance(blk, B.Table) and _is_spec_table(blk):
                            yield node, part, blk, scope
            else:
                yield from walk_overviews(section.children, part, part_tokens)

    for part in parts:
        yield from walk_overviews(part.sections, part, _expand_tokens(part.part.label))


def enrich(rows: list[dict], parts) -> list[dict]:
    """Fill blank golden.csv cells and add manual-only specs (Infrared, AC adapter,
    Keyboard, DSP/ESS/Enhanced Video cards) from IBM's Product Overview tables."""
    if not rows or not parts:
        return rows
    enriched = [dict(r) for r in rows]
    # Track values added from manual overviews so multi-row features (e.g. Standard + Option RAM) combine cleanly.
    added: dict[tuple[int, str], list[str]] = {}
    row_index = {id(r): idx for idx, r in enumerate(enriched)}

    for _, _, table, scope in _iter_overview_tables(parts):
        scoped_rows = _match_variants(enriched, scope) or enriched
        for cells in table.rows[1:]:
            if len(cells) != 2:
                continue
            label = " ".join(_cell_items(cells[0]))
            raw_items = _cell_items(cells[1])
            if not label or not raw_items:
                continue
            field_key, inline_tokens = _feature_target(label)
            if not field_key:
                continue
            target_rows = (
                _match_variants(scoped_rows, inline_tokens)
                if inline_tokens
                else scoped_rows
            )
            if not target_rows:
                continue
            for item_tokens, clean_items in _split_inline_variant_items(
                raw_items, target_rows
            ):
                final_rows = (
                    _match_variants(target_rows, item_tokens)
                    if item_tokens
                    else target_rows
                )
                for row in final_rows:
                    # Never overwrite curated golden.csv values; only fill blank cells.
                    if (row.get(field_key) or "").strip():
                        continue
                    bucket = added.setdefault((row_index[id(row)], field_key), [])
                    for piece in clean_items:
                        if piece and piece not in bucket:
                            bucket.append(piece)

    for (idx, field_key), pieces in added.items():
        enriched[idx][field_key] = " | ".join(pieces)
    return enriched


def _is_pure_spec_section(section) -> bool:
    """True if a section contains only a Feature|Description spec table and short intro text."""
    has_spec_table = False
    for blk in section.blocks:
        if isinstance(blk, B.Table):
            if _is_spec_table(blk):
                has_spec_table = True
            else:
                return False
        elif isinstance(blk, (B.Para, B.Note)):
            continue
        else:
            return False
    return has_spec_table or bool(section.children)


def _promote_depth(section, delta: int) -> None:
    section.depth = max(1, section.depth + delta)
    for child in section.children:
        _promote_depth(child, delta)


def _prune_sections(sections: list) -> list:
    kept = []
    for section in sections:
        if not OVERVIEW.match(section.title.strip()):
            section.children = _prune_sections(section.children)
            kept.append(section)
            continue
        has_any_spec = any(
            isinstance(blk, B.Table) and _is_spec_table(blk)
            for node in section.walk()
            for blk in node.blocks
        )
        if not has_any_spec:
            kept.append(
                section
            )  # e.g. Dock II operational overview (Security/Main Card)
            continue
        # Keep any non-spec child sections (e.g. 390E Fn Key Combinations, Status Indicators).
        for child in section.children:
            if not _is_pure_spec_section(child):
                _promote_depth(child, section.depth - child.depth)
                kept.append(child)
    return kept


def prune_overviews(parts) -> None:
    """Remove redundant Product Overview spec sections (top-level or nested) from the
    manual body after their data has been merged into #specifications, preserving any
    non-spec child sections (such as Fn Key Combinations and Status Indicators)."""
    for part in parts:
        part.sections = _prune_sections(part.sections)


def load(types: tuple[str, ...], path: Path = GOLDEN) -> list[dict]:
    """golden.csv rows for any of the machine types, in file order."""
    with path.open(encoding="utf-8", newline="") as handle:
        return [
            row
            for row in csv.DictReader(handle)
            if set((row["machine_type"] or "").split(";")) & set(types)
        ]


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
    return (
        '<div class="table-scroll"><table class="data-table spec-matrix">'
        f'<caption>Specifications by variant</caption><thead><tr><th scope="col">Specification</th>{head}'
        f'</tr></thead><tbody>{"".join(body)}</tbody></table></div>'
    )


def _cell_items(cell: B.Cell) -> list[str]:
    items: list[str] = []
    for block in cell.blocks:
        if isinstance(block, B.Para):
            items.append(block.text)
        elif isinstance(block, B.ListBlock):
            items += [
                " ".join(b.text for b in item.blocks if isinstance(b, B.Para))
                for item in block.items
            ]
    return [item for item in items if item]


def overview(parts, name: str) -> tuple[list[dict], tuple[tuple[str, str], ...]]:
    """Variant rows and fields from the manual's Feature | Description overview tables;
    "Product Overview (P75)" names its variant, otherwise it is the machine."""
    rows, fields = [], {}
    for part in parts:
        for section in part.walk():
            match = OVERVIEW.fullmatch(section.title.strip())
            table = next((b for b in section.blocks if isinstance(b, B.Table)), None)
            if not match or not table or not _is_spec_table(table):
                continue
            row = {"variant": match["variant"] or name}
            for cells in table.rows[1:]:
                label = (
                    _clean_text(" ".join(_cell_items(cells[0])))
                    if len(cells) == 2
                    else ""
                )
                items = (
                    [_clean_text(x) for x in _cell_items(cells[1]) if _clean_text(x)]
                    if label
                    else []
                )
                if items:
                    row[label] = " | ".join(items)
                    fields.setdefault(label, label)
            rows.append(row)
    return rows, tuple(fields.items())


def model_codes(rows: list[dict], types: tuple[str, ...]) -> str:
    """IBM type-model numbers per variant, folded away under a summary."""
    lines, total = [], set()
    for row in rows:
        codes = [
            c.strip()
            for c in (row.get("ibm_model_codes") or "").split(";")
            if c.strip() and not c.strip().endswith("-ALL")
        ]
        if codes:
            total.update(codes)
            lines.append(
                f'<tr><th scope="row">{escape(row["variant"])}</th><td>{escape(", ".join(codes))}</td></tr>'
            )
    if not lines:
        return ""
    noun = "model" if len(total) == 1 else "models"
    return (
        '<details class="model-codes"><summary>IBM model codes &mdash; '
        f'{len(total)} {noun} of machine type {escape(" / ".join(types))}</summary>'
        '<div class="table-scroll"><table class="data-table"><thead><tr><th scope="col">Variant</th>'
        f'<th scope="col">Model codes</th></tr></thead><tbody>{"".join(lines)}</tbody></table></div></details>'
    )
