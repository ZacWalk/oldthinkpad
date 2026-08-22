"""Turn the manuals' hand-numbered FRU/action cells into real lists.

IBM's Symptom-to-FRU, error-code and beep-code tables list the parts to replace
in order: "1. Reseat the connector  2. System Board". The capture kept that
numbering as text separated by `<br />` inside each cell, so screen readers and
the stylesheet saw one run-on paragraph, and some sequences spilled into extra
rows whose first cell is empty. This tool, per table outside the generated
Product Overview:

  1. merges numbered continuation rows (empty first cell, numbering carries on
     from the row above) back into the row they belong to - only in tables
     without row/column spans, where cell positions are unambiguous;
  2. rewrites a cell that starts at "1." with sequential numbers into
     `<ol><li>`, keeping a one-item `<ol>` because the manuals print
     "1. System Board" and a column should line up;
  3. unwraps `<th><strong>…</strong></th>`, which is already bold.

Across the page body it also drops the quote marks the capture left inside
internal link text ('Memory Checkout' -> Memory Checkout) and restores the
space after a bold label such as `<strong>NOTE:</strong>Do`.

Cells it cannot settle by rule - a nested list, a bulleted or "Note" line
mixed into the numbering, numbering that does not run 1..n - are left alone and
listed in the report with their line numbers for hand repair. `<pre>` blocks
are never touched.

    python -m tools.reconcile_parts.fru_tables              # report only
    python -m tools.reconcile_parts.fru_tables 2630.html --diff
    python -m tools.reconcile_parts.fru_tables --apply
"""
from __future__ import annotations

import argparse
import difflib
from dataclasses import dataclass, field
from pathlib import Path
import re
import sys

PARTS_DIR = Path("web/templates/parts")

OVERVIEW_RE = re.compile(
    r'<article\b[^>]*\bid="product-overview"[^>]*>.*?</article>', re.S)
PRE_RE = re.compile(r"<pre\b.*?</pre>", re.S | re.I)
TABLE_RE = re.compile(r"<table\b[^>]*>.*?</table>", re.S)
TBODY_RE = re.compile(r"(<tbody\b[^>]*>)(.*?)(</tbody>)", re.S)
ROW_RE = re.compile(r"([ \t]*)<tr\b([^>]*)>.*?</tr>[ \t]*\n?", re.S)
CELL_RE = re.compile(r"<(td|th)\b([^>]*)>(.*?)</\1>", re.S)
TD_RE = re.compile(r"(?P<indent>[ \t]*)(?P<open><td\b[^>]*>)(?P<body>.*?)</td>", re.S)
TH_STRONG_RE = re.compile(r"(<th\b[^>]*>)\s*<strong>([^<]*)</strong>\s*(</th>)")
BR_RE = re.compile(r"<br\s*/?>", re.I)
NUMBER_RE = re.compile(r"(\d+)\.\s+")
QUOTED_LINK_RE = re.compile(r"(<a\s+href=\"#[^\"]+\"[^>]*>)\s*'([^'<]+?)'\s*(</a>)")
LABEL_SPACE_RE = re.compile(r"(<strong>[^<]{1,40}:</strong>)(?=[A-Za-z0-9(])")
ADJACENT_STRONG_RE = re.compile(r"</strong>\s+<strong>")
BULLET_RE = re.compile("^(?:[\u2022\u00b7\ufffd*o-]\\s)")
NOTE_RE = re.compile(r"^(?:<strong>\s*)?(?:note|attention|caution|danger|warning)\b", re.I)


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", fragment)).replace("&nbsp;", " ").strip()


def _squash(fragment: str) -> str:
    return re.sub(r"\s+", " ", fragment).strip()


@dataclass
class Report:
    converted_multi: int = 0
    converted_single: int = 0
    rows_merged: int = 0
    th_unwrapped: int = 0
    links_unquoted: int = 0
    labels_spaced: int = 0
    skipped: list[tuple[int, str, str]] = field(default_factory=list)

    def changed(self) -> int:
        return (self.converted_multi + self.converted_single + self.rows_merged
                + self.th_unwrapped + self.links_unquoted + self.labels_spaced)


def split_items(body: str) -> tuple[list[str] | None, str]:
    """Return the list items of a numbered cell body, or (None, reason)."""
    if not re.match(r"\s*1\.\s", body):
        return None, "not numbered"
    if re.search(r"<(?:ol|ul|table|p|div)\b", body, re.I):
        return None, "cell already holds block content"
    items: list[str] = []
    for segment in (s.strip() for s in BR_RE.split(body)):
        if not segment:
            continue
        number = NUMBER_RE.match(segment)
        if number:
            if int(number.group(1)) != len(items) + 1:
                return None, f"numbering jumps to {number.group(1)}"
            items.append(segment[number.end():].strip())
        elif not items:
            return None, "text before item 1"
        elif BULLET_RE.match(_text(segment) + " ") or NOTE_RE.match(segment):
            return None, "bullet or note line inside the numbering"
        else:
            # A line the capture wrapped: it continues the item above.
            items[-1] = f"{items[-1]} {segment}"
        # A number the capture left inline ("…device.</strong> 2. Check…") still
        # starts an item when it is exactly the next one due and follows the end
        # of a sentence, a bracket or a closing tag.
        while True:
            inline = re.search(rf"(?<=[.)>:])\s+{len(items) + 1}\.\s+", items[-1])
            if not inline:
                break
            head, tail = items[-1][:inline.start()], items[-1][inline.end():]
            items[-1:] = [head.strip(), tail.strip()]
    if not items or not all(_text(item) for item in items):
        return None, "empty item"
    return [ADJACENT_STRONG_RE.sub(" ", _squash(item)) for item in items], ""


def render_list(indent: str, open_tag: str, items: list[str]) -> str:
    lines = [f"{open_tag}", f"{indent}  <ol>"]
    lines += [f"{indent}    <li>{item}</li>" for item in items]
    lines += [f"{indent}  </ol>", f"{indent}</td>"]
    return "\n".join(lines)


def _numbered_count(body: str) -> int:
    items, _ = split_items(body)
    return len(items) if items else 0


def merge_rows(tbody: str, report: Report) -> str:
    rows = list(ROW_RE.finditer(tbody))
    if not rows:
        return tbody
    out: list[str] = []
    cursor = 0
    previous: list[list[str]] | None = None  # [attrs, body] per cell of the last kept row
    previous_row: tuple[str, str] = ("", "")  # (indent, <tr …> attributes)
    pending_index = 0
    for match in rows:
        out.append(tbody[cursor:match.start()])
        cursor = match.end()
        cells = CELL_RE.findall(match.group(0))
        texts = [_text(body) for _, _, body in cells]
        all_td = bool(cells) and all(tag == "td" for tag, _, _ in cells)
        is_continuation = (
            previous is not None and all_td and len(cells) == len(previous)
            and texts[0] == "" and any(texts[1:])
        )
        if is_continuation:
            for j in range(1, len(cells)):
                if not texts[j]:
                    continue
                number = NUMBER_RE.match(texts[j])
                if not number or int(number.group(1)) != _numbered_count(previous[j][1]) + 1:
                    is_continuation = False
                    break
        if is_continuation:
            for j in range(1, len(cells)):
                if texts[j]:
                    previous[j][1] = previous[j][1].rstrip() + "<br />" + cells[j][2].strip()
            out[pending_index] = _render_row(*previous_row, previous)
            report.rows_merged += 1
            continue
        out.append(match.group(0))
        if all_td:
            previous = [[attrs, body] for _, attrs, body in cells]
            previous_row = (match.group(1), match.group(2))
            pending_index = len(out) - 1
        else:
            previous = None
    out.append(tbody[cursor:])
    return "".join(out)


def _render_row(indent: str, tr_attrs: str, cells: list[list[str]]) -> str:
    inner = "".join(f"{indent}  <td{attrs}>{body}</td>\n" for attrs, body in cells)
    return f"{indent}<tr{tr_attrs}>\n{inner}{indent}</tr>\n"


def convert_table(table: str, report: Report, line_of) -> str:
    if table.count("<table") > 1:
        report.skipped.append((line_of(0), "table", "nested table"))
        return table
    if not re.search(r"\b(?:row|col)span=", table):
        table = TBODY_RE.sub(lambda m: m.group(1) + merge_rows(m.group(2), report) + m.group(3), table)

    def convert_cell(match: re.Match) -> str:
        body = match.group("body")
        if not re.match(r"\s*1\.\s", body):
            return match.group(0)
        items, reason = split_items(body)
        if items is None:
            report.skipped.append((line_of(match.start()), "cell", f"{reason}: {_text(body)[:70]}"))
            return match.group(0)
        if len(items) > 1:
            report.converted_multi += 1
        else:
            report.converted_single += 1
        return match.group("indent") + render_list(match.group("indent"), match.group("open"), items)

    table = TD_RE.sub(convert_cell, table)
    table, unwrapped = TH_STRONG_RE.subn(r"\1\2\3", table)
    report.th_unwrapped += unwrapped
    return table


def transform(text: str) -> tuple[str, Report]:
    report = Report()
    head, sep, rest = text.partition("{% raw %}")
    if not sep:
        raise ValueError("missing {% raw %} block")
    inner, sep2, tail = rest.partition("{% endraw %}")
    base_line = head.count("\n") + 1

    protected: list[tuple[int, int]] = [m.span() for m in OVERVIEW_RE.finditer(inner)]
    protected += [m.span() for m in PRE_RE.finditer(inner)]
    protected.sort()

    pieces: list[str] = []
    cursor = 0
    for start, end in protected:
        if start < cursor:
            continue
        pieces.append(_transform_open(inner[cursor:start], report, base_line + inner.count("\n", 0, cursor)))
        pieces.append(inner[start:end])
        cursor = end
    pieces.append(_transform_open(inner[cursor:], report, base_line + inner.count("\n", 0, cursor)))
    return head + sep + "".join(pieces) + sep2 + tail, report


def _transform_open(chunk: str, report: Report, first_line: int) -> str:
    def table_sub(match: re.Match) -> str:
        offset = match.start()
        return convert_table(
            match.group(0), report,
            lambda pos, offset=offset: first_line + chunk.count("\n", 0, offset + pos))

    chunk = TABLE_RE.sub(table_sub, chunk)
    chunk, unquoted = QUOTED_LINK_RE.subn(r"\1\2\3", chunk)
    report.links_unquoted += unquoted
    chunk, spaced = LABEL_SPACE_RE.subn(r"\1 ", chunk)
    report.labels_spaced += spaced
    return chunk


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("files", nargs="*", help="restrict to template basenames, e.g. 2630.html")
    parser.add_argument("--apply", action="store_true", help="write the changes")
    parser.add_argument("--diff", action="store_true", help="print a unified diff")
    parser.add_argument("--skipped", action="store_true", help="list cells left for hand repair")
    args = parser.parse_args(argv)

    paths = sorted(PARTS_DIR.glob("*.html"))
    if args.files:
        wanted = set(args.files)
        paths = [p for p in paths if p.name in wanted]

    totals = Report()
    for path in paths:
        original = path.read_text(encoding="utf-8")
        updated, report = transform(original)
        print(f"{path.name}: lists {report.converted_multi} multi + {report.converted_single} single, "
              f"rows merged {report.rows_merged}, th unwrapped {report.th_unwrapped}, "
              f"links unquoted {report.links_unquoted}, labels spaced {report.labels_spaced}, "
              f"left for review {len(report.skipped)}")
        if args.skipped:
            for line, kind, why in report.skipped:
                print(f"    {path.name}:{line} [{kind}] {why}")
        if args.diff and updated != original:
            sys.stdout.writelines(difflib.unified_diff(
                original.splitlines(keepends=True), updated.splitlines(keepends=True),
                fromfile=f"a/{path.name}", tofile=f"b/{path.name}", n=1))
        if args.apply and updated != original:
            path.write_text(updated, encoding="utf-8")
        for name in ("converted_multi", "converted_single", "rows_merged", "th_unwrapped",
                     "links_unquoted", "labels_spaced"):
            setattr(totals, name, getattr(totals, name) + getattr(report, name))
        totals.skipped += report.skipped
    print(f"\nTOTAL: lists {totals.converted_multi} multi + {totals.converted_single} single, "
          f"rows merged {totals.rows_merged}, th unwrapped {totals.th_unwrapped}, "
          f"links unquoted {totals.links_unquoted}, labels spaced {totals.labels_spaced}, "
          f"left for review {len(totals.skipped)}"
          + ("" if args.apply else "  (report only; pass --apply to write)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
