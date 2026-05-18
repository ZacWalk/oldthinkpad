"""Generate the one "Product Overview" section on each page, from golden.csv.

It replaces three overlapping sections that used to sit in group-overview: the
generated "Hardware Specifications" matrix, the generated "Models and
Specifications" table, and the captured "Product Overview" tables. The captured
ones were cross-contaminated - 2603 carried the L40 SX's table, and 2619, 2620
and 9545 all carried the same 355x/360x/370C/750x tables - so consolidating on
one derived source removes the duplication and the wrong data together.

golden.csv merges a teardown-level specification survey with IBM's own product
records, and covers all 21 machine types on the site - 78 variants in total. It
carries the detail a restorer actually needs and the service manuals mostly
assume: chipset, RAM type and ceiling, display panel, battery chemistry, power
connector, PC Card slots and BIOS, plus the bus and CMOS RAM facts curated in
golden-extras.csv.

One matrix is emitted per page: specs down the side, variants across the top,
with runs of identical values merged into a single cell. Most of a ThinkPad
family is shared, so merging turns a wall of repeated text into a short list of
the things that actually differ. Underneath it, a collapsed table maps IBM's
model codes to those variants - the label on the underside is the one thing a
reader can check against the machine in front of them.

Where the merged sources disagree, the conflict is shown rather than silently
resolved.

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

# Everything this section supersedes, so a rerun cannot leave a stale copy or a
# second overview behind (2625 carried two).
SUPERSEDED = ("product-overview", "hardware-specifications", "models-and-specifications")
SECTION_RE = re.compile(
    r'[ \t]*<article class="doc-section" id="(?:'
    + "|".join(rf"{re.escape(sid)}(?:-[^\"]*)?" for sid in SUPERSEDED)
    + r')">.*?</article>\n?',
    re.DOTALL,
)
ANCHOR_RE = re.compile(r'<h2 class="doc-content-heading">[^<]*</h2>\n')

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
    ("power_supply", "Power supply"),
    ("media_drives", "Media drives"),
    ("pc_cards", "PC Cards"),
    ("networking", "Networking"),
    ("other_io", "Ports"),
    ("bios", "BIOS"),
    ("pointing_device", "Pointing device"),
]

UNKNOWN = {"unknown", "none listed", "n/a", ""}


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# golden.csv tags each side of a conflict with the dataset it came from; the
# survey's own name is not published.
SOURCE_LABELS = {"macdat": "survey"}


def _relabel_sources(text: str) -> str:
    for raw, shown in SOURCE_LABELS.items():
        text = re.sub(rf"\b{re.escape(raw)}\b", shown, text, flags=re.I)
    return text


def _cell(value: str) -> str:
    """Source packs several facts into one field with ' | ' separators."""
    out = []
    for part in (value or "").split("|"):
        part = part.strip(" -")
        if not part or part.lower() in UNKNOWN:
            continue
        # Drop "CPU Type: Unknown" style pairs rather than printing the label.
        _, sep, tail = part.partition(":")
        if sep and tail.strip().lower() in UNKNOWN:
            continue
        out.append(_escape(part))
    return "<br />".join(out) if out else "&mdash;"


def load_variants() -> dict[str, list[dict]]:
    if not GOLDEN_PATH.exists():
        raise SystemExit(f"{GOLDEN_PATH} not found")
    with GOLDEN_PATH.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))

    by_code: dict[str, list[dict]] = collections.defaultdict(list)
    for row in rows:
        for code in (row.get("machine_type") or "").split(";"):
            code = code.strip()
            if code:
                by_code[code].append(row)
    # File order is survey order, i.e. roughly chronological within a
    # family. Sorting by name instead would interleave the generations and
    # break up the runs of shared values the matrix merges on.
    return by_code


def _name(variant: dict) -> str:
    return _escape(re.sub(r"^IBM\s+", "", variant.get("variant") or ""))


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
        if all(cell == "&mdash;" for cell in cells):
            continue
        rows.append((label, _runs(cells)))
    if not rows:
        return []

    total = len(variants)
    # Wide tables would otherwise push the whole page into horizontal scroll.
    lines = [f'{indent}<div class="table-scroll">']
    lines.append(f'{indent}  <table class="data-table spec-matrix">')
    lines.append(f"{indent}    <thead>")
    lines.append(f"{indent}      <tr>")
    lines.append(f'{indent}        <th scope="col">Spec</th>')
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


def _codes(value: str, code: str) -> list[str]:
    """Only this page's machine type: a variant can span two (760C is 9546, 760L is 9547)."""
    prefix = f"{code}-"
    return [c.strip() for c in (value or "").split(";") if c.strip().startswith(prefix)]


def _model_codes(code: str, variants: list[dict], indent: str) -> list[str]:
    """Map IBM's model codes onto the variants, in a collapsed disclosure.

    `ibm_model_codes` is per-variant but incomplete: a truncated product_name in
    the IBM report ("THINKPAD" with no model) breaks the join for six machine
    types. `ibm_type_model_codes` is the complete per-type list, so whatever the
    variants do not account for is listed once at the end rather than dropped.
    """
    attributed: list[tuple[str, list[str]]] = []
    seen: set[str] = set()
    for v in variants:
        codes = sorted(set(_codes(v.get("ibm_model_codes", ""), code)) - seen)
        if codes:
            seen.update(codes)
            attributed.append((_name(v), codes))

    everything = set()
    for v in variants:
        everything |= set(_codes(v.get("ibm_type_model_codes", ""), code))
    residual = sorted(everything - seen)
    if not attributed and not residual:
        return []

    total = len(seen) + len(residual)
    inner = indent + "  "
    lines = [f'{indent}<details class="model-codes">']
    lines.append(
        f"{inner}<summary>IBM model codes &mdash; {total} model"
        f"{'s' if total != 1 else ''} of machine type {code}</summary>"
    )
    lines.append(f'{inner}<table class="data-table">')
    lines.append(f"{inner}  <thead>")
    lines.append(f'{inner}    <tr><th scope="col">Variant</th><th scope="col">Model codes</th></tr>')
    lines.append(f"{inner}  </thead>")
    lines.append(f"{inner}  <tbody>")
    for name, codes in attributed:
        lines.append(
            f'{inner}    <tr><th scope="row">{name}</th>'
            f"<td>{_escape(', '.join(codes))}</td></tr>"
        )
    if residual:
        # IBM's record names these only as "THINKPAD", so they cannot be tied
        # to a variant without inventing the attribution.
        lines.append(
            f'{inner}    <tr><th scope="row">Variant not recorded</th>'
            f"<td>{_escape(', '.join(residual))}</td></tr>"
        )
    lines.append(f"{inner}  </tbody>")
    lines.append(f"{inner}</table>")
    lines.append(f"{indent}</details>")
    return lines


def build_section(code: str, variants: list[dict], indent: str) -> str:
    inner = indent + "  "
    body = inner + "  "
    lines = [f'{indent}<article class="doc-section" id="{SECTION_ID}">']
    lines.append(f'{inner}<h3 class="doc-section-title">')
    lines.append(f'{inner}  Product Overview <a class="anchor-link"')
    lines.append(f'{inner}href="#{SECTION_ID}"')
    lines.append(f'{inner}aria-label="Permalink to Product Overview">#</a>')
    lines.append(f"{inner}</h3>")

    conflicts = [v for v in variants if (v.get("conflicts") or "").strip()]
    if conflicts:
        lines.append(f'{inner}<div class="callouts">')
        for v in conflicts:
            lines.append(
                f'{inner}  <p class="callout"><strong>Sources disagree</strong> for '
                f"{_escape(v.get('variant', ''))}: "
                f"{_escape(_relabel_sources(v['conflicts']))}.</p>"
            )
        lines.append(f"{inner}</div>")

    lines.append(f'{inner}<div class="page-body">')
    lines.append(f'{body}<p class="custom-intro">')
    if len(variants) == 1:
        lines.append(
            f"{body}  What this machine shipped with, from a teardown-level survey and IBM's own "
            f"product records. Use it to check a candidate machine before ordering parts."
        )
    else:
        lines.append(
            f"{body}  {len(variants)} variants of this machine type, side by side. A cell spanning "
            f"several columns is shared by those models, so the narrow cells are the differences "
            f"&mdash; memory type, battery chemistry and panel are what usually change across a range."
        )
    lines.append(f"{body}</p>")
    lines.extend(_table(variants, body))
    lines.extend(_model_codes(code, variants, body))
    lines.append(f"{inner}</div>")
    lines.append(f"{indent}</article>")
    return "\n".join(lines)


def apply_to(code: str, variants: list[dict]) -> bool:
    path = PARTS_DIR / f"{code}.html"
    if not path.exists():
        return False
    source = SECTION_RE.sub("", path.read_text(encoding="utf-8"))
    anchor = ANCHOR_RE.search(source)
    if not anchor:
        raise ValueError(f"{path.name}: no <h2 class='doc-content-heading'> to anchor to")

    section = build_section(code, variants, " " * 8)
    block = f'        <section class="doc-group" id="group-overview">\n{section}\n        </section>\n'
    source = source[: anchor.end()] + block + source[anchor.end() :]
    path.write_text(source, encoding="utf-8")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="write the sections")
    parser.add_argument("--report", action="store_true", help="summarise coverage")
    args = parser.parse_args(argv)

    by_code = load_variants()
    codes = sorted(p.stem for p in PARTS_DIR.glob("*.html"))
    written = 0
    for code in codes:
        variants = by_code.get(code)
        if not variants:
            print(f"  {code}: (no specification data)")
            continue
        names = ", ".join(re.sub(r"^IBM\s+", "", v["variant"]) for v in variants[:4])
        print(f"  {code}: {len(variants):3} variants  {names}")
        if args.apply:
            apply_to(code, variants)
            written += 1
    if args.apply:
        print(f"\nwrote a Product Overview section to {written} pages")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
