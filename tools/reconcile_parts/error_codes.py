"""Rejoin the Numeric Error Codes tables, where one entry spans several rows.

In the manuals an entry is a block: the left column lists a code and often its
sub-codes, the right column is a numbered FRU/Action list. Neither column has a
fixed height. The capture emitted one <tr> per source LINE and zipped the two
columns together, so sub-code 201 ends up owning action item "2." and a code
whose list wrapped ends up owning nothing at all.

9548 escaped this and shows the intended shape - one row per code, sub-codes and
the whole action list each in a single cell.

A row CONTINUES the entry above when its action cell is
  * empty                       - the code list was taller than the action list
  * "2." .. "9."                - the numbered action list carried on
  * lowercase                   - a sentence carried on
or when its code cell is a bare sub-code gloss ("8611 : System bus error."), or
when its code is a specific instance of the wildcard above it (8611 under 861X).
Those last two additionally require that the row does NOT open its own "1."
action list - 602 sits under 601, 6XX but is a real entry with its own FRUs.
Otherwise it starts a new entry. Text is concatenated, never dropped or reworded.

    python -m tools.reconcile_parts.error_codes
    python -m tools.reconcile_parts.error_codes --show 9546.html
    python -m tools.reconcile_parts.error_codes --apply
"""
from __future__ import annotations

import argparse
import collections
from pathlib import Path
import re

PARTS_DIR = Path("web/templates/parts")
SECTION_ID = "numeric-error-codes"

ARTICLE = re.compile(r"<article\b[^>]*id=\"([^\"]+)\"[^>]*>", re.S)
TABLE = re.compile(
    r"(?P<indent>[ \t]*)<table\b(?P<attrs>[^>]*)>(?P<body>(?:(?!<table\b).)*?)</table>", re.S)
THEAD = re.compile(r"<thead\b[^>]*>(.*?)</thead>", re.S)
ROW = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.S)
CELL = re.compile(r"<(?P<tag>t[dh])\b[^>]*>(?P<html>.*?)</(?P=tag)>", re.S)
CONTINUES = re.compile(r"^(?:[2-9]\s*[.)]\s|[a-z])")
FRESH_LIST = re.compile(r"^1\s*[.)]\s")
SUBCODE = re.compile(r"^\d{3,4}\s*:")
LEADING_CODE = re.compile(r"^\s*(\d{3,5})\b")
WILDCARD = re.compile(r"\b[0-9X]{3,5}\b")


def _instance_of(previous: str, current: str) -> bool:
    """True when 8611 sits under 861X - a sub-code of the entry above, not a new
    entry. Requires an explicit X, so a plain code like 0211 never matches."""
    code = LEADING_CODE.match(current)
    if not code:
        return False
    for token in WILDCARD.findall(previous):
        if "X" in token and re.fullmatch(token.replace("X", r"\d"), code.group(1)):
            return True
    return False


def text(html: str) -> str:
    return re.sub(r"[\s\u00a0]+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def _section(source: str) -> tuple[int, int] | None:
    marks = list(ARTICLE.finditer(source))
    for i, m in enumerate(marks):
        if m.group(1) == SECTION_ID:
            return m.start(), (marks[i + 1].start() if i + 1 < len(marks) else len(source))
    return None


def _rows(body: str) -> list[list[str]]:
    out = []
    for row in ROW.finditer(body):
        cells = [c.group("html") for c in CELL.finditer(row.group(1))]
        if len(cells) == 2:
            out.append(cells)
    return out


def merge(rows: list[list[str]]) -> tuple[list[list[str]], int]:
    out: list[list[str]] = []
    merged = 0
    for left, right in rows:
        value = text(right)
        code_shaped = SUBCODE.match(text(left)) or (
            bool(out) and _instance_of(text(out[-1][0]), text(left)))
        carries_on = (not value or CONTINUES.match(value)
                      or (code_shaped and not FRESH_LIST.match(value)))
        if out and carries_on:
            out[-1][0] = f"{out[-1][0].strip()} {left.strip()}".strip()
            if right.strip():
                out[-1][1] = f"{out[-1][1].strip()} {right.strip()}".strip()
            merged += 1
            continue
        out.append([left, right])
    return out, merged


def _render(indent: str, attrs: str, head: str, rows: list[list[str]]) -> str:
    pad = indent + "  "
    out = [f"{indent}<table{attrs}>", f"{pad}<thead>{head}</thead>", f"{pad}<tbody>"]
    for left, right in rows:
        out += [f"{pad}  <tr>", f"{pad}    <td>{left.strip()}</td>",
                f"{pad}    <td>{right.strip()}</td>", f"{pad}  </tr>"]
    out += [f"{pad}</tbody>", f"{indent}</table>"]
    return "\n".join(out)


CALLOUTS = re.compile(r'(?P<open>[ \t]*<div class="callouts">\n)(?P<body>.*?)'
                      r'(?P<close>[ \t]*</div>\n)(?=[ \t]*<div class="page-body">)', re.S)
CALLOUT_P = re.compile(r'(?P<open>[ \t]*<p class="callout">\n)(?P<body>.*?)'
                       r"(?P<close>[ \t]*</p>\n)", re.S)
SCROLL_TABLE = re.compile(
    r'[ \t]*<div class="table-scroll">\n(?:(?!</div>).)*?</table>\n[ \t]*</div>\n', re.S)
CODE_STRONG = re.compile(r"<strong>\s*(?:[0-9]{2,4}|I999\d+)\s*</strong>")


def _strip_duplicate_callout(section: str) -> tuple[str, collections.Counter]:
    """The triage copy of this table is a duplicate of the real one below it -
    on two pages flattened into a paragraph with "|" column rules, on a third
    left as a whole second table. Only the Note is unique to it."""
    hits: collections.Counter = collections.Counter()
    match = CALLOUTS.search(section)
    if not match:
        return section, hits
    body = match.group("body")
    reference = text(section[match.end():])

    def redundant(fragment: str) -> bool:
        words = [w for w in text(fragment).split() if w != "|"]
        return bool(words) and sum(w in reference for w in words) / len(words) > 0.97

    table = SCROLL_TABLE.search(body)
    if table and redundant(table.group(0)):
        body = body[: table.start()] + body[table.end():]
        hits["duplicate table"] += 1

    para = CALLOUT_P.search(body)
    if para and "|" in para.group("body"):
        code = CODE_STRONG.search(para.group("body"))
        if code and redundant(para.group("body")[code.start():]):
            note = re.sub(r"\s*\|\s*", " ", para.group("body")[: code.start()])
            note = re.sub(r"\s+", " ", note).strip()
            indent = re.match(r"[ \t]*", para.group("open")).group(0) + "  "
            body = (body[: para.start()] + para.group("open") + f"{indent}{note}\n"
                    + para.group("close") + body[para.end():])
            hits["flattened copy"] += 1

    if not hits:
        return section, hits
    return section[: match.start("body")] + body + section[match.end("body"):], hits


def convert(source: str, show: bool = False) -> tuple[str, collections.Counter]:
    counts: collections.Counter = collections.Counter()
    span = _section(source)
    if not span:
        return source, counts
    start, end = span
    section = source[start:end]

    out: list[str] = []
    pos = 0
    for match in TABLE.finditer(section):
        head = THEAD.search(match.group("body"))
        if not head:
            continue
        rows = _rows(match.group("body"))
        head_rows = _rows(head.group(1))
        rows = rows[len(head_rows):]
        if len(rows) < 3:
            continue
        new_rows, merged = merge(rows)
        if not merged:
            continue
        if show:
            for left, right in new_rows:
                print("   %-52s | %s" % (text(left)[:52], text(right)[:60]))
        out.append(section[pos : match.start()])
        out.append(_render(match.group("indent"), match.group("attrs"),
                           head.group(1), new_rows))
        counts["rows merged"] += merged
        counts["entries"] = counts.get("entries", 0) + len(new_rows)
        counts["tables"] += 1
        pos = match.end()
    out.append(section[pos:])
    section = "".join(out)
    section, extra = _strip_duplicate_callout(section)
    counts.update(extra)
    return source[:start] + section + source[end:], counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="write the changes")
    parser.add_argument("--show", metavar="FILE", help="print the merged table for one page")
    args = parser.parse_args(argv)

    paths = sorted(PARTS_DIR.glob("*.html"))
    if args.show:
        paths = [p for p in paths if p.name == args.show]

    grand: collections.Counter = collections.Counter()
    for path in paths:
        source = path.read_text(encoding="utf-8")
        new, counts = convert(source, show=bool(args.show))
        if not counts:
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
