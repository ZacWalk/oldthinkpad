"""Give the captured FRU parts listings a real table structure.

The listings were fixed-width text. The conversion that produced these pages
promoted the first line of each block into <thead>, so ten of the eleven tables
on nine pages announce a part and its FRU number as column headers. Everything
else that the fixed-width layout expressed through indentation and blank lines -
category headings, the contents of a kit, a wrapped part name, a note - arrived
as rows with an empty second cell, which is indistinguishable in HTML.

Rows with no FRU number are therefore classified rather than treated alike:

  continuation  the name wrapped. Either this row opens with "(" or the row
                above ends with a comma. Merged back into one row, which is what
                reunites a part with the FRU number that slipped a line.
  kit item      we are inside an "(Includes the following:)" block, so this is a
                component of the kit above and shares its FRU number. 9546 has
                two such kits, 30 rows between them - as headings they were
                nonsense.
  note          a "NOTE:" block; absorbs the rows after it into one cell.
  heading       anything else - a real category, spanning both columns.

Cell inner HTML is preserved verbatim; nothing is reflowed or reworded.

Tables are selected structurally - no row wider than two cells, and either a
"FRU P/N" column or enough second cells holding a part number - so the rule
cannot wander into the keystroke, pinout or error-code tables.

    python -m tools.reconcile_parts.parts_tables
    python -m tools.reconcile_parts.parts_tables --apply
"""
from __future__ import annotations

import argparse
import collections
from pathlib import Path
import re

PARTS_DIR = Path("web/templates/parts")

TABLE = re.compile(
    r"(?P<indent>[ \t]*)<table\b(?P<attrs>[^>]*)>(?P<body>(?:(?!<table\b).)*?)</table>", re.S)
ROW = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.S)
CELL = re.compile(r"<(?P<tag>t[dh])\b(?P<attrs>[^>]*)>(?P<html>.*?)</(?P=tag)>", re.S)
THEAD = re.compile(r"<thead\b[^>]*>(.*?)</thead>", re.S)
# An IBM FRU number always ends in a digit. Without that anchor the pattern also
# matches memory sizes like "16000KB", which pulled in the Memory Checkout table.
FRU = re.compile(r"^[0-9][0-9A-Z]{4,6}[0-9]$")
KIT_OPENER = re.compile(r"^\(Incl", re.I)
NOTE_OPENER = re.compile(r"^note\s*:", re.I)


def text(html: str) -> str:
    return re.sub(r"[\s\u00a0]+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def _rows(body: str) -> list[list[str]]:
    """Rows as [left, right] inner HTML. A row already converted to a spanning
    heading is flattened back so classification always sees the same shape."""
    out: list[list[str]] = []
    for row in ROW.finditer(body):
        cells = [c.group("html") for c in CELL.finditer(row.group(1))]
        out.append(cells if len(cells) != 1 else [cells[0], ""])
    return out


def _selected(rows: list[list[str]], head: list[list[str]]) -> bool:
    if len(rows) < 2 or any(len(r) != 2 for r in rows):
        return False
    if head and text(head[0][1]) == "FRU P/N":
        return True
    frus = sum(1 for r in rows if FRU.match(text(r[1])))
    return frus >= max(2, int(len(rows) * 0.4))


def _merge_continuations(rows: list[list[str]]) -> tuple[list[list[str]], int]:
    """Rejoin a part name that wrapped onto further lines, carrying its FRU."""
    out: list[list[str]] = []
    merged = 0
    for left, right in rows:
        if out:
            prev_left, prev_right = text(out[-1][0]), text(out[-1][1])
            if prev_left and not NOTE_OPENER.match(prev_left):
                opens = text(left).startswith("(") and not KIT_OPENER.match(text(left))
                if not prev_right and (opens or prev_left.endswith(",")):
                    out[-1][0] = f"{out[-1][0].strip()} {left.strip()}"
                    out[-1][1] = right
                    merged += 1
                    continue
                # Tail of an entry whose FRU number sat on the earlier line.
                if prev_right and not text(right) and prev_left.endswith(","):
                    out[-1][0] = f"{out[-1][0].strip()} {left.strip()}"
                    merged += 1
                    continue
        out.append([left, right])
    return out, merged


def _classify(rows: list[list[str]]) -> list[tuple[str, list[str]]]:
    out: list[tuple[str, list[str]]] = []
    in_kit = False
    i = 0
    while i < len(rows):
        left, right = rows[i]
        if text(right):
            in_kit = False
            out.append(("data", [left, right]))
            i += 1
            continue
        label = text(left)
        if NOTE_OPENER.match(label):
            parts = [left.strip()]
            i += 1
            while i < len(rows) and not text(rows[i][1]):
                parts.append(rows[i][0].strip())
                i += 1
            out.append(("note", [" ".join(parts), ""]))
            continue
        if KIT_OPENER.match(label):
            in_kit = True
        out.append(("kit" if in_kit else "heading", [left, ""]))
        i += 1
    return out


def _rebuild(indent: str, attrs: str, head: list[list[str]],
             rows: list[tuple[str, list[str]]], counts: collections.Counter) -> str:
    pad = indent + "  "
    out = [f"{indent}<table{attrs}>", f"{pad}<thead>", f"{pad}  <tr>"]
    if head:
        # 2630 labels only the second column, leaving the first header blank.
        out.append(f"{pad}    <th>{head[0][0].strip() or 'Part'}</th>")
        out.append(f"{pad}    <th>{head[0][1].strip()}</th>")
    else:
        out.append(f"{pad}    <th>Part</th>")
        out.append(f"{pad}    <th>FRU P/N</th>")
        counts["header added"] += 1
    out += [f"{pad}  </tr>", f"{pad}</thead>", f"{pad}<tbody>"]

    for kind, (left, right) in rows:
        if kind == "heading":
            out += [f'{pad}  <tr class="group-row">',
                    f'{pad}    <th colspan="2" scope="colgroup">{left.strip()}</th>',
                    f"{pad}  </tr>"]
            counts["headings"] += 1
        elif kind == "note":
            out += [f'{pad}  <tr class="note-row">',
                    f'{pad}    <td colspan="2">{left}</td>',
                    f"{pad}  </tr>"]
            counts["notes"] += 1
        else:
            attr = ' class="sub-item"' if kind == "kit" else ""
            if kind == "kit":
                counts["kit items"] += 1
            out += [f"{pad}  <tr{attr}>", f"{pad}    <td>{left.strip()}</td>",
                    f"{pad}    <td>{right.strip()}</td>", f"{pad}  </tr>"]
    out += [f"{pad}</tbody>", f"{indent}</table>"]
    return "\n".join(out)


def convert(source: str) -> tuple[str, collections.Counter]:
    counts: collections.Counter = collections.Counter()
    out: list[str] = []
    pos = 0
    for match in TABLE.finditer(source):
        body = match.group("body")
        head_block = THEAD.search(body)
        head = _rows(head_block.group(1)) if head_block else []
        rows = _rows(body)
        if not _selected(rows, head):
            continue

        local: collections.Counter = collections.Counter()
        # A header names its second column; a data row holds a FRU number there.
        if head and (not text(head[0][1]) or FRU.match(text(head[0][1]))):
            local["data rows out of thead"] += 1
            head = []
        else:
            rows = rows[len(head):]

        rows, merged = _merge_continuations(rows)
        if merged:
            local["rows merged"] = merged
        rebuilt = _rebuild(match.group("indent"), match.group("attrs"),
                           head, _classify(rows), local)
        if rebuilt == match.group(0):
            continue
        out.append(source[pos : match.start()])
        out.append(rebuilt)
        counts.update(local)
        counts["tables"] += 1
        pos = match.end()
    out.append(source[pos:])
    return "".join(out), counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="write the changes")
    parser.add_argument("files", nargs="*", help="restrict to template basenames")
    args = parser.parse_args(argv)

    paths = sorted(PARTS_DIR.glob("*.html"))
    if args.files:
        paths = [p for p in paths if p.name in set(args.files)]

    grand: collections.Counter = collections.Counter()
    for path in paths:
        source = path.read_text(encoding="utf-8")
        new, counts = convert(source)
        if not counts or new == source:
            continue
        grand.update(counts)
        detail = ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))
        print(f"  {path.name:12} {detail}")
        if args.apply:
            path.write_text(new, encoding="utf-8")

    print("\n" + ", ".join(f"{k}={v}" for k, v in sorted(grand.items()))
          + ("" if args.apply else "  (report only - pass --apply)"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
