"""Generate the one "Product Overview" section on each page, from golden.csv.

It replaces three overlapping sections that used to sit in group-overview: the
generated "Hardware Specifications" matrix, the generated "Models and
Specifications" table, and the captured "Product Overview" tables. The captured
ones were cross-contaminated - 2603 carried the L40 SX's table, and 2619, 2620
and 9545 all carried the same 355x/360x/370C/750x tables - so consolidating on
one derived source removes the duplication and the wrong data together.

golden.csv merges a teardown-level specification survey with IBM's own product
records, and covers every machine type on the site. tools/build_golden.py
normalises its values (units, phrasing, unknowns dropped) and applies the
corrections in golden-corrections.csv, each of which cites the IBM manual page
that settles it. It carries the detail a restorer actually needs and the
service manuals mostly assume: chipset, RAM type and ceiling, display panel,
battery chemistry, power connector, PC Card slots and BIOS, plus the bus and
CMOS RAM facts curated in golden-extras.csv.

One matrix is emitted per page: specs down the side, variants across the top,
with runs of identical values merged into a single cell. Most of a ThinkPad
family is shared, so merging turns a wall of repeated text into a short list of
the things that actually differ. A field with several items (ports, panels,
processor options) becomes a list inside its cell. Underneath, a collapsed
table maps IBM's model codes to those variants - the label on the underside is
the one thing a reader can check against the machine in front of them.

Three pages cover two machine types each (8551 also carries the 8533 N33 SX,
9546 the 9547 760L/EL/XL and 765L, 9548 the 9549 770ED/X/Z); their variants and
model codes are gathered from both types.

Where the merged sources disagree and no manual has settled it, the conflict is
shown rather than silently resolved; `--report` lists it with the corrections.

Reruns reuse the existing overview group, keep any source link crossref.py
injected into the section, and remove only empty generated wrappers. Ambiguous
group layouts are rejected before writing service content.

    python -m tools.reconcile_parts.specs --report
    python -m tools.reconcile_parts.specs --apply
"""
from __future__ import annotations

import argparse
import collections
import csv
from pathlib import Path
import re

GOLDEN_PATH = Path("golden.csv")
PARTS_DIR = Path("web/templates/parts")
SECTION_ID = "product-overview"

# Pages whose machine name covers a second machine type (CONVENTIONS 1.9).
PAGE_TYPES = {"8551": ("8551", "8533"), "9546": ("9546", "9547"), "9548": ("9548", "9549")}
TYPE_TO_PAGE = {mt: page for page, types in PAGE_TYPES.items() for mt in types}

# Everything this section supersedes, so a rerun cannot leave a stale copy or a
# second overview behind (2625 carried two).
SUPERSEDED = ("product-overview", "hardware-specifications", "models-and-specifications")
SECTION_RE = re.compile(
    r'[ \t]*<article class="doc-section" id="(?:'
    + "|".join(rf"{re.escape(sid)}(?:-[^\"]*)?" for sid in SUPERSEDED)
    + r')">.*?</article>\n?',
    re.DOTALL,
)
OVERVIEW_ARTICLE_RE = re.compile(
    rf'<article class="doc-section" id="{SECTION_ID}">.*?</article>', re.DOTALL
)
# crossref.py owns this line; it survives regeneration untouched, indentation
# included, so a crossref run after this one finds nothing to change.
SOURCE_LINE_RE = re.compile(r'[ \t]*<p class="mt-source">.*?</p>', re.DOTALL)
ANCHOR_RE = re.compile(r'<h2 class="doc-content-heading">[^<]*</h2>\n')
OVERVIEW_OPEN = '<section class="doc-group" id="group-overview">'
EMPTY_OVERVIEW_RE = re.compile(
    r"[ \t]*" + re.escape(OVERVIEW_OPEN) + r"\s*</section>\n?"
)
OVERVIEW_ID_RE = re.compile(r"""(?<![\w:-])id\s*=\s*["']group-overview["']""")

# Reading order: what identifies a machine, then what is inside it, then what
# it plugs into.
ROWS = [
    ("release_date", "Released"),
    ("cpu", "Processor"),
    ("chipset", "Chipset"),
    ("bus_architecture", "Bus"),
    ("ram", "Memory"),
    ("cmos_ram", "CMOS RAM"),
    ("storage", "Storage"),
    ("display", "Display"),
    ("graphics", "Graphics"),
    ("audio", "Audio"),
    ("main_battery", "Main battery"),
    ("cmos_battery", "CMOS battery"),
    ("power_supply", "Power connector"),
    ("media_drives", "Media drives"),
    ("pc_cards", "PC Card slots"),
    ("networking", "Networking"),
    ("other_io", "Ports"),
    ("bios", "BIOS"),
    ("pointing_device", "Pointing device"),
]

UNKNOWN = {"unknown", "none listed", "n/a", ""}
EMPTY = "&mdash;"
NUMBER_WORDS = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen "
    "fourteen fifteen sixteen seventeen eighteen nineteen twenty"
).split()


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _number(count: int) -> str:
    return NUMBER_WORDS[count] if count < len(NUMBER_WORDS) else str(count)


# golden.csv tags each side of a conflict with the dataset it came from; the
# survey's own name is not published.
SOURCE_LABELS = {"macdat": "the survey", "ibm": "IBM's product record", "map": "the page map"}
CONFLICT_RE = re.compile(r"^(\w+):\s*(\w+)\s*\[([^\]]*)\]\s*vs\s*(\w+)\s*\[([^\]]*)\]$")
CONFLICT_FIELDS = {"cpu_speed": ("processor speed", " MHz"), "machine_type": ("machine type", "")}


def _conflict_text(conflict: str) -> str:
    """'cpu_speed: macdat [33] vs ibm [66]'
    -> 'processor speed: the survey gives 33 MHz, IBM's product record 66 MHz'."""
    match = CONFLICT_RE.match(conflict.strip())
    if not match:
        return conflict.strip()
    field, left, left_values, right, right_values = match.groups()
    label, unit = CONFLICT_FIELDS.get(field, (field.replace("_", " "), ""))

    def values(raw: str) -> str:
        items = [v.strip(" '\"") for v in raw.split(",") if v.strip(" '\"")]
        return " or ".join(items) + unit

    return (
        f"{label}: {SOURCE_LABELS.get(left, left)} gives {values(left_values)}, "
        f"{SOURCE_LABELS.get(right, right)} {values(right_values)}"
    )


def _items(value: str) -> list[str]:
    """golden.csv separates the items of a multi-valued field with ' | '."""
    out = []
    for part in (value or "").split("|"):
        part = part.strip().lstrip("-").strip()
        if part and part.lower() not in UNKNOWN:
            out.append(part)
    return out


def _cell(value: str) -> str:
    """One item reads as text; several become a list, never <br />-joined lines."""
    items = [_escape(item) for item in _items(value)]
    if not items:
        return EMPTY
    if len(items) == 1:
        return items[0]
    return "<ul>" + "".join(f"<li>{item}</li>" for item in items) + "</ul>"


def page_types(code: str) -> tuple[str, ...]:
    return PAGE_TYPES.get(code, (code,))


def load_variants() -> dict[str, list[dict]]:
    """Rows of golden.csv per page, in file order, each row at most once per page."""
    if not GOLDEN_PATH.exists():
        raise SystemExit(f"{GOLDEN_PATH} not found")
    with GOLDEN_PATH.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))

    by_page: dict[str, list[dict]] = collections.defaultdict(list)
    for row in rows:
        pages = []
        for code in (row.get("machine_type") or "").split(";"):
            code = code.strip()
            page = TYPE_TO_PAGE.get(code, code)
            if code and page not in pages:
                pages.append(page)
        for page in pages:
            by_page[page].append(row)
    # File order is survey order, i.e. roughly chronological within a
    # family. Sorting by name instead would interleave the generations and
    # break up the runs of shared values the matrix merges on.
    return by_page


def _name(variant: dict) -> str:
    name = re.sub(r"^IBM\s+", "", variant.get("variant") or "")
    return _escape(re.sub(r"(\d)(MHz)\b", r"\1 \2", name))


def _runs(cells: list[str]) -> list[tuple[str, int]]:
    """Collapse adjacent equal values into (value, span) pairs."""
    runs: list[list] = []
    for cell in cells:
        if runs and runs[-1][0] == cell:
            runs[-1][1] += 1
        else:
            runs.append([cell, 1])
    return [(value, span) for value, span in runs]


def _table(variants: list[dict], indent: str) -> list[str]:
    rows = []
    for key, label in ROWS:
        cells = [_cell(v.get(key, "")) for v in variants]
        if all(cell == EMPTY for cell in cells):
            continue
        rows.append((label, _runs(cells)))
    if not rows:
        return []

    total = len(variants)
    caption = "Specifications by variant" if total > 1 else f"{_name(variants[0])} specifications"
    # Wide tables would otherwise push the whole page into horizontal scroll.
    lines = [f'{indent}<div class="table-scroll">']
    lines.append(f'{indent}  <table class="data-table spec-matrix">')
    lines.append(f"{indent}    <caption>{caption}</caption>")
    lines.append(f"{indent}    <thead>")
    lines.append(f"{indent}      <tr>")
    lines.append(f'{indent}        <th scope="col">Specification</th>')
    for v in variants:
        lines.append(f'{indent}        <th scope="col">{_name(v)}</th>')
    lines.append(f"{indent}      </tr>")
    lines.append(f"{indent}    </thead>")
    lines.append(f"{indent}    <tbody>")
    for label, runs in rows:
        lines.append(f"{indent}      <tr>")
        lines.append(f'{indent}        <th scope="row">{label}</th>')
        for value, span in runs:
            attrs = f' colspan="{span}"' if span > 1 else ""
            # A value shared by the whole family is background, not a difference.
            if span == total and total > 1:
                attrs += ' class="spec-common"'
            lines.append(f"{indent}        <td{attrs}>{value}</td>")
        lines.append(f"{indent}      </tr>")
    lines.append(f"{indent}    </tbody>")
    lines.append(f"{indent}  </table>")
    lines.append(f"{indent}</div>")
    return lines


def _codes(value: str, types: tuple[str, ...]) -> list[str]:
    """Only this page's machine types: a variant can span two (240X is 2609 and 2612)."""
    prefixes = tuple(f"{mt}-" for mt in types)
    return [c.strip() for c in (value or "").split(";") if c.strip().startswith(prefixes)]


def _model_codes(code: str, variants: list[dict], indent: str) -> list[str]:
    """Map IBM's model codes onto the variants, in a collapsed disclosure.

    `ibm_model_codes` is per-variant but incomplete: a truncated product_name in
    the IBM report ("THINKPAD" with no model) breaks the join for six machine
    types. `ibm_type_model_codes` is the complete per-type list, so whatever the
    variants do not account for is listed once at the end rather than dropped.
    """
    types = page_types(code)
    attributed: list[tuple[str, list[str]]] = []
    seen: set[str] = set()
    for v in variants:
        codes = sorted(set(_codes(v.get("ibm_model_codes", ""), types)) - seen)
        if codes:
            seen.update(codes)
            attributed.append((_name(v), codes))

    everything = set()
    for v in variants:
        everything |= set(_codes(v.get("ibm_type_model_codes", ""), types))
    residual = sorted(everything - seen)
    if not attributed and not residual:
        return []

    present = [mt for mt in types if any(c.startswith(f"{mt}-") for c in seen | everything)]
    kind = (
        f"machine type {present[0]}" if len(present) == 1
        else f"machine types {', '.join(present[:-1])} and {present[-1]}"
    )
    total = len(seen) + len(residual)
    inner = indent + "  "
    lines = [f'{indent}<details class="model-codes">']
    lines.append(
        f"{inner}<summary>IBM model codes &mdash; {total} model"
        f"{'s' if total != 1 else ''} of {kind}</summary>"
    )
    lines.append(f'{inner}<div class="table-scroll">')
    lines.append(f'{inner}  <table class="data-table">')
    lines.append(f"{inner}    <thead>")
    lines.append(f'{inner}      <tr><th scope="col">Variant</th><th scope="col">Model codes</th></tr>')
    lines.append(f"{inner}    </thead>")
    lines.append(f"{inner}    <tbody>")
    for name, codes in attributed:
        lines.append(
            f'{inner}      <tr><th scope="row">{name}</th>'
            f"<td>{_escape(', '.join(codes))}</td></tr>"
        )
    if residual:
        # IBM's record names these only as "THINKPAD", so they cannot be tied
        # to a variant without inventing the attribution.
        lines.append(
            f'{inner}      <tr><th scope="row">Variant not recorded</th>'
            f"<td>{_escape(', '.join(residual))}</td></tr>"
        )
    lines.append(f"{inner}    </tbody>")
    lines.append(f"{inner}  </table>")
    lines.append(f"{inner}</div>")
    lines.append(f"{indent}</details>")
    return lines


def _intro(variants: list[dict]) -> str:
    sources = "compiled from a hardware survey and IBM's product records"
    if len(variants) == 1:
        return f"{sources[0].upper()}{sources[1:]}. A dash means no source records the value."
    return (
        f"{_number(len(variants)).capitalize()} variants side by side, {sources}. A value "
        f"spanning several columns applies to each of those variants; a dash means no source "
        f"records it."
    )


def build_section(code: str, variants: list[dict], indent: str, source_line: str = "") -> str:
    inner = indent + "  "
    body = inner + "  "
    lines = [f'{indent}<article class="doc-section" id="{SECTION_ID}">']
    lines.append(f'{inner}<h3 class="doc-section-title">')
    lines.append(f'{inner}  Product Overview <a class="anchor-link"')
    lines.append(f'{inner}href="#{SECTION_ID}"')
    lines.append(f'{inner}aria-label="Permalink to Product Overview">#</a>')
    lines.append(f"{inner}</h3>")
    if source_line:
        lines.append(source_line if source_line[:1].isspace() else f"{inner}{source_line}")

    lines.append(f'{inner}<div class="page-body">')
    lines.append(f'{body}<p class="custom-intro">{_intro(variants)}</p>')
    for v in variants:
        for conflict in (v.get("conflicts") or "").split(";"):
            if conflict.strip():
                lines.append(
                    f'{body}<p class="callout callout-note"><strong>Sources disagree:</strong> '
                    f"{_name(v)}, {_escape(_conflict_text(conflict))}.</p>"
                )
    lines.extend(_table(variants, body))
    lines.extend(_model_codes(code, variants, body))
    lines.append(f"{inner}</div>")
    lines.append(f"{indent}</article>")
    return "\n".join(lines)


def _source_line(source: str) -> str:
    article = OVERVIEW_ARTICLE_RE.search(source)
    line = SOURCE_LINE_RE.search(article.group(0)) if article else None
    return line.group(0) if line else ""


def apply_to(code: str, variants: list[dict]) -> bool:
    path = PARTS_DIR / f"{code}.html"
    if not path.exists():
        return False
    original = path.read_text(encoding="utf-8")
    source_line = _source_line(original)
    # Drop wrappers that were already empty, then the old section. A group the
    # old section leaves empty is reused rather than recreated, so its
    # indentation (restructure.py's) survives.
    source = SECTION_RE.sub("", EMPTY_OVERVIEW_RE.sub("", original))
    anchor = ANCHOR_RE.search(source)
    if not anchor:
        raise ValueError(f"{path.name}: no <h2 class='doc-content-heading'> to anchor to")

    overview_start = source.find(OVERVIEW_OPEN)
    overview_ids = len(OVERVIEW_ID_RE.findall(source))
    if overview_ids != (1 if overview_start >= 0 else 0):
        raise ValueError(f"{path.name}: ambiguous overview groups; no changes written")
    if overview_start >= 0 and (
        overview_start < anchor.end()
        or source[anchor.end() : overview_start].strip()
    ):
        raise ValueError(f"{path.name}: overview group is not directly after the service heading")

    section = build_section(code, variants, " " * 8, source_line=source_line)
    # restructure.py moves every article byte-for-byte from its "<article" tag,
    # which leaves the tag at column 0. Starting there too keeps the two tools
    # from re-indenting each other's output on every run of the chain.
    section = section.lstrip()
    if overview_start >= 0:
        overview_end = overview_start + len(OVERVIEW_OPEN)
        source = source[:overview_end] + "\n" + section + source[overview_end:]
    else:
        block = f"        {OVERVIEW_OPEN}\n{section}\n        </section>\n"
        source = source[: anchor.end()] + block + source[anchor.end() :]
    if source != original:
        path.write_text(source, encoding="utf-8")
    return True


def report(code: str, variants: list[dict]) -> list[str]:
    """Coverage, open conflicts and manual corrections for one page."""
    names = ", ".join(re.sub(r"^IBM\s+", "", v["variant"]) for v in variants[:4])
    more = f" (+{len(variants) - 4} more)" if len(variants) > 4 else ""
    lines = [f"  {code}: {len(variants):3} variants  {names}{more}"]
    for v in variants:
        name = re.sub(r"^IBM\s+", "", v["variant"])
        for conflict in (v.get("conflicts") or "").split(";"):
            if conflict.strip():
                lines.append(f"        CONFLICT {name}: {_conflict_text(conflict)}")
        for note in (v.get("evidence") or "").split("; "):
            if note.strip():
                lines.append(f"        evidence {name}: {note.strip()}")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="write the sections")
    parser.add_argument("--report", action="store_true", help="summarise coverage")
    args = parser.parse_args(argv)

    by_page = load_variants()
    codes = sorted(p.stem for p in PARTS_DIR.glob("*.html"))
    written = conflicts = 0
    for code in codes:
        variants = by_page.get(code)
        if not variants:
            print(f"  {code}: (no specification data)")
            continue
        lines = report(code, variants)
        conflicts += sum("CONFLICT" in line for line in lines)
        print("\n".join(lines if args.report else lines[:1]))
        if args.apply:
            apply_to(code, variants)
            written += 1
    print(f"\n{conflicts} unresolved source conflict{'s' if conflicts != 1 else ''}")
    if args.apply:
        print(f"wrote a Product Overview section to {written} pages")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
