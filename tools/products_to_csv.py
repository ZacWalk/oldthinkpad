"""Convert the IBM hardware export-classification report (products.txt) to CSV.

Source: IBM "Hardware export classification lookup", searched with ECCN = ALL and
Hardware classification ID = ALL, saved as text (468,518 rows, ~95 MB, cp1252).
The raw download is not kept in the repo - re-run the lookup to rebuild it.

The source is a fixed-width report:

    IDENT ECCN            TYPE    MODEL CODE PRODUCT NAME              APP  ...
    ----- --------------- ------- ----- ---- ------------------------- ---- ...
    F1az  EAR99           0013    ALL        BADGE PUNCH               ...

Column spans are read from the dashed ruler line rather than hard-coded, and a
handful of records are wrapped onto a second physical line (the continuation is
the right-aligned tail of the record).

Usage:
    python tools/products_to_csv.py
    python tools/products_to_csv.py --input products.txt --output products.csv
    python tools/products_to_csv.py --types-from parts.md --classic \
        --output products-site.csv
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from collections import Counter
from pathlib import Path

ENCODING = "cp1252"

# One name per ruler segment, in order.
COLUMNS = [
    "ident",
    "eccn",
    "machine_type",
    "model",
    "feature_code",
    "product_name",
    "app",
    "ctp",
    "processor_type",
    "processor_speed",
    "num_processors",
    "ccats",
    "comments",
]

RULER_RE = re.compile(r"^-{3,}(?: +-{3,})+ *$")
WS_RE = re.compile(r"\s+")

# Pre-2000 ThinkPads plus ThinkPad docks/expansion hardware. The report has no
# date column; the era shows in the naming - numeric models (240..820, 755, 770)
# and the i Series ran to 1999, the A/T/X/R letter series start in 2000.
CLASSIC_RE = re.compile(
    r"^(IBM )?THINKPAD ?-?\d"
    r"|THINKPAD I[ -]SERIES"
    r"|THINKPAD.*(DOCK|PORT REPLICATOR|EXPANSION)"
    r"|SELECTADOCK|ULTRABASE|ULTRABAY"
    r"|DOCKING STATION FOR THINK"
)


def find_ruler(lines) -> tuple[list[tuple[int, int]], int]:
    """Return (spans, ruler_index) from the first ruler line in the preamble."""
    for i, line in enumerate(lines):
        if RULER_RE.match(line):
            spans = [(m.start(), m.end()) for m in re.finditer(r"-+", line)]
            if len(spans) == len(COLUMNS):
                return spans, i
    raise SystemExit("could not locate the column ruler line in the report header")


def norm(value: str) -> str:
    return WS_RE.sub(" ", value).strip()


def read_types(path: Path) -> set[str]:
    """Pull 4-digit machine types out of a text file (e.g. parts.md)."""
    return set(re.findall(r"\b\d{4}\b", path.read_text(encoding="utf-8")))


def layout(src: Path) -> tuple[list[tuple[int, int]], int, int]:
    """Return (spans, body_start, record_width) for the report."""
    with src.open("r", encoding=ENCODING, newline="") as fh:
        preamble = [next(fh).rstrip("\r\n") for _ in range(300)]
    spans, ruler_at = find_ruler(preamble[:40])
    body_start = ruler_at + 1
    # The ruler carries trailing spaces, so measure the real width from the data.
    width = Counter(len(l) for l in preamble[body_start:] if l[:5].strip()).most_common(
        1
    )[0][0]
    return spans, body_start, width


def types_matching_name(src: Path, pattern: re.Pattern) -> set[str]:
    """Machine types having at least one record whose product name matches.

    Type-level rather than row-level: product names are truncated at 25 chars and
    some rows carry only "THINKPAD", so a row filter would drop siblings.
    """
    spans, body_start, _ = layout(src)
    type_span = spans[COLUMNS.index("machine_type")]
    name_span = spans[COLUMNS.index("product_name")]
    found: set[str] = set()
    with src.open("r", encoding=ENCODING, newline="") as fh:
        for lineno, raw in enumerate(fh):
            if lineno < body_start or not raw[:5].strip():
                continue
            if pattern.search(norm(raw[slice(*name_span)])):
                found.add(norm(raw[slice(*type_span)]))
    return found


def convert(src: Path, dst: Path, types: set[str] | None = None) -> dict[str, int]:
    spans, body_start, width = layout(src)
    type_span = spans[COLUMNS.index("machine_type")]

    stats = {"records": 0, "joined": 0, "skipped": 0, "filtered_out": 0}

    with src.open("r", encoding=ENCODING, newline="") as fh, dst.open(
        "w", encoding="utf-8", newline=""
    ) as out:
        writer = csv.writer(out)
        writer.writerow(COLUMNS)
        pending: str | None = None

        def flush(row: str) -> None:
            if types is not None and norm(row[slice(*type_span)]) not in types:
                stats["filtered_out"] += 1
                return
            fields = [norm(row[s:e]) for s, e in spans[:-1]]
            fields.append(norm(row[spans[-1][0] :]))  # comments run to end of line
            writer.writerow(fields)
            stats["records"] += 1

        for lineno, raw in enumerate(fh):
            if lineno < body_start:
                continue
            line = raw.rstrip("\r\n")
            if not line.strip():
                continue
            if line[:5].strip():
                if pending is not None:
                    flush(pending)
                pending = line
            elif pending is not None:
                # Wrapped record: the continuation is the tail of the full-width line.
                pending = pending.ljust(max(0, width - len(line))) + line
                stats["joined"] += 1
            else:
                stats["skipped"] += 1
        if pending is not None:
            flush(pending)
    return stats


def main(argv: list[str] | None = None) -> int:
    root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=root / "products.txt")
    parser.add_argument("--output", type=Path, default=root / "products.csv")
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--types", help="comma-separated machine types to keep, e.g. 2609,2635"
    )
    group.add_argument(
        "--types-from",
        type=Path,
        help="keep only machine types found in this file, e.g. parts.md",
    )
    parser.add_argument(
        "--classic",
        action="store_true",
        help="also keep pre-2000 ThinkPads and ThinkPad docks (see CLASSIC_RE)",
    )
    parser.add_argument(
        "--name-regex",
        help="also keep machine types with any product name matching this regex",
    )
    args = parser.parse_args(argv)

    types: set[str] | None = None
    if args.types:
        types = {t.strip() for t in args.types.split(",") if t.strip()}
    elif args.types_from:
        types = read_types(args.types_from)
    for pattern in (
        CLASSIC_RE if args.classic else None,
        re.compile(args.name_regex) if args.name_regex else None,
    ):
        if pattern is not None:
            types = (types or set()) | types_matching_name(args.input, pattern)
    if types is not None:
        print(f"keeping {len(types)} machine types", file=sys.stderr)

    stats = convert(args.input, args.output, types)
    print(
        f"{args.output}: {stats['records']:,} records "
        f"({stats['joined']} wrapped lines joined, {stats['skipped']} lines skipped, "
        f"{stats['filtered_out']:,} filtered out)",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
