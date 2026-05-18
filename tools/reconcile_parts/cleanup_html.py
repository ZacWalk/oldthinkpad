"""Audit part templates and apply conservative, source-preserving HTML cleanup."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import re

from bs4 import BeautifulSoup


PARTS_DIR = Path("web/templates/parts")
TABLE_TAG = re.compile(r"<table\b(?P<attrs>[^>]*)>", re.IGNORECASE)
CLASS_ATTR = re.compile(
    r"(?P<prefix>\bclass\s*=\s*)(?P<quote>['\"])(?P<value>.*?)(?P=quote)",
    re.IGNORECASE | re.DOTALL,
)
LEADING_LIST_DASH = re.compile(
    r"(?P<open><li\b[^>]*>)(?P<space>\s*)-(?=[\s\u00a0])(?:[ \t\u00a0]+)?",
    re.IGNORECASE,
)
BLOCK_IN_PARAGRAPH = re.compile(
    r"<p\b[^>]*>(?:(?!</p>).)*<(?:address|article|aside|blockquote|div|dl|fieldset|"
    r"figure|footer|form|h[1-6]|header|hr|main|nav|ol|p|pre|section|table|ul)\b",
    re.IGNORECASE | re.DOTALL,
)


@dataclass
class Audit:
    tables: int = 0
    tables_missing_class: int = 0
    tables_missing_thead: int = 0
    tables_missing_tbody: int = 0
    leading_list_dashes: int = 0
    direct_nested_lists: int = 0
    duplicate_ids: int = 0
    empty_elements: int = 0
    repeated_nbsp_runs: int = 0
    fragmented_list_candidates: int = 0
    block_in_paragraph: int = 0

    def __iadd__(self, other: "Audit") -> "Audit":
        for field_name in self.__dataclass_fields__:
            setattr(self, field_name, getattr(self, field_name) + getattr(other, field_name))
        return self


@dataclass
class Finding:
    kind: str
    line: int
    confidence: str
    message: str
    context: dict[str, str | int | list[str]]


def split_raw_block(source: str) -> tuple[str, str, str]:
    before, marker, remainder = source.partition("{% raw %}")
    if not marker:
        raise ValueError("missing {% raw %} marker")
    inner, marker, after = remainder.partition("{% endraw %}")
    if not marker:
        raise ValueError("missing {% endraw %} marker")
    return before + "{% raw %}", inner, "{% endraw %}" + after


def audit_source(source: str) -> Audit:
    _before, inner, _after = split_raw_block(source)
    soup = BeautifulSoup(inner, "lxml")
    audit = Audit()

    tables = soup.find_all("table")
    audit.tables = len(tables)
    audit.tables_missing_class = sum(
        "data-table" not in (table.get("class") or []) for table in tables
    )
    audit.tables_missing_thead = sum(table.find("thead", recursive=False) is None for table in tables)
    audit.tables_missing_tbody = sum(table.find("tbody", recursive=False) is None for table in tables)
    audit.leading_list_dashes = len(LEADING_LIST_DASH.findall(inner))
    audit.block_in_paragraph = len(BLOCK_IN_PARAGRAPH.findall(inner))

    for parent in soup.find_all(["ul", "ol"]):
        audit.direct_nested_lists += len(parent.find_all(["ul", "ol"], recursive=False))

    ids = [tag["id"] for tag in soup.find_all(attrs={"id": True})]
    audit.duplicate_ids = len(ids) - len(set(ids))
    audit.empty_elements = sum(
        not tag.get_text(strip=True) and tag.find(True) is None
        for tag in soup.find_all(["p", "li", "th", "td"])
    )

    for text_node in soup.find_all(string=True):
        if text_node.find_parent(["pre", "code"]):
            continue
        audit.repeated_nbsp_runs += len(re.findall(r"\u00a0{2,}", str(text_node)))

    for parent in soup.find_all(["ul", "ol"]):
        items = parent.find_all("li", recursive=False)
        for first, second in zip(items, items[1:]):
            first_text = " ".join(first.get_text(" ", strip=True).split())
            second_text = " ".join(second.get_text(" ", strip=True).split())
            if (
                first_text
                and second_text
                and not re.search(r"[.!?:;)]$", first_text)
                and re.match(r"[a-z]", second_text)
            ):
                audit.fragmented_list_candidates += 1

    return audit


def source_findings(source: str) -> list[Finding]:
    before, inner, _after = split_raw_block(source)
    line_offset = before.count("\n")
    soup = BeautifulSoup(inner, "html.parser")
    findings: list[Finding] = []

    def source_line(tag) -> int:
        return line_offset + (tag.sourceline or 1)

    for table in soup.find_all("table"):
        if table.find("thead", recursive=False) is not None:
            continue
        rows = table.find_all("tr", recursive=False)
        if not rows:
            tbody = table.find("tbody", recursive=False)
            rows = tbody.find_all("tr", recursive=False) if tbody else []
        samples = [
            " | ".join(cell.get_text(" ", strip=True)[:80] for cell in row.find_all(["th", "td"], recursive=False))
            for row in rows[:2]
        ]
        findings.append(
            Finding(
                kind="missing-thead",
                line=source_line(table),
                confidence="review",
                message="Table has no direct <thead>; verify whether it is data or layout content.",
                context={"classes": table.get("class", []), "sample_rows": samples},
            )
        )

    for tag in soup.find_all(["p", "li", "th", "td"]):
        if tag.get_text(strip=True) or tag.find(True) is not None:
            continue
        removable = tag.name in {"p", "li"} and not tag.attrs
        findings.append(
            Finding(
                kind="empty-element",
                line=source_line(tag),
                confidence="high" if removable else "review",
                message=(
                    "Empty unadorned element is likely removable."
                    if removable
                    else "Empty table cell or attributed element may preserve source layout."
                ),
                context={"tag": tag.name, "attributes": dict(tag.attrs)},
            )
        )

    for parent in soup.find_all(["ul", "ol"]):
        items = parent.find_all("li", recursive=False)
        for first, second in zip(items, items[1:]):
            first_text = " ".join(first.get_text(" ", strip=True).split())
            second_text = " ".join(second.get_text(" ", strip=True).split())
            if not (
                first_text
                and second_text
                and not re.search(r"[.!?:;)]$", first_text)
                and re.match(r"[a-z]", second_text)
            ):
                continue
            findings.append(
                Finding(
                    kind="fragmented-list-candidate",
                    line=source_line(first),
                    confidence="review",
                    message="Adjacent list items may be one OCR-fragmented sentence.",
                    context={
                        "first": first_text[:240],
                        "second": second_text[:240],
                        "second_line": source_line(second),
                    },
                )
            )

    for match in re.finditer(r"\u00a0{2,}", inner):
        findings.append(
            Finding(
                kind="repeated-nbsp",
                line=line_offset + inner.count("\n", 0, match.start()) + 1,
                confidence="review",
                message="Repeated nonbreaking spaces may encode extracted columns or diagrams.",
                context={"length": len(match.group(0))},
            )
        )

    return findings


def add_table_class(match: re.Match[str]) -> str:
    attrs = match.group("attrs")
    class_match = CLASS_ATTR.search(attrs)
    if class_match:
        classes = class_match.group("value").split()
        if "data-table" in classes:
            return match.group(0)
        classes.append("data-table")
        replacement = (
            class_match.group("prefix")
            + class_match.group("quote")
            + " ".join(classes)
            + class_match.group("quote")
        )
        attrs = attrs[:class_match.start()] + replacement + attrs[class_match.end():]
    else:
        attrs += ' class="data-table"'
    return f"<table{attrs}>"


def clean_source(source: str) -> tuple[str, int, int]:
    before, inner, after = split_raw_block(source)
    table_edits = 0

    def replace_table(match: re.Match[str]) -> str:
        nonlocal table_edits
        replacement = add_table_class(match)
        table_edits += replacement != match.group(0)
        return replacement

    cleaned_inner = TABLE_TAG.sub(replace_table, inner)
    cleaned_inner, dash_edits = LEADING_LIST_DASH.subn(
        lambda match: match.group("open") + match.group("space"),
        cleaned_inner,
    )
    return before + cleaned_inner + after, table_edits, dash_edits


def format_audit(path: Path, audit: Audit) -> str:
    return (
        f"{path.name}: tables={audit.tables}, missing-data-table={audit.tables_missing_class}, "
        f"missing-thead={audit.tables_missing_thead}, missing-tbody={audit.tables_missing_tbody}, "
        f"list-dashes={audit.leading_list_dashes}, direct-nested-lists={audit.direct_nested_lists}, "
        f"duplicate-ids={audit.duplicate_ids}, empty-elements={audit.empty_elements}, "
        f"nbsp-runs={audit.repeated_nbsp_runs}, fragmented-list-candidates="
        f"{audit.fragmented_list_candidates}, block-in-p={audit.block_in_paragraph}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="*", help="restrict to template basenames")
    parser.add_argument("--apply", action="store_true", help="apply guarded safe fixes")
    parser.add_argument("--json", action="store_true", help="emit line-numbered JSON findings")
    args = parser.parse_args()

    paths = sorted(PARTS_DIR.glob("*.html"))
    if args.files:
        wanted = set(args.files)
        paths = [path for path in paths if path.name in wanted]

    total = Audit()
    json_report: dict[str, dict[str, object]] = {}
    table_edits = 0
    dash_edits = 0
    for path in paths:
        source = path.read_bytes().decode("utf-8")
        before = audit_source(source)
        if args.json:
            json_report[path.name] = {
                "summary": before.__dict__,
                "findings": [finding.__dict__ for finding in source_findings(source)],
            }
        else:
            print(format_audit(path, before))
        total += before
        if not args.apply:
            continue

        cleaned, file_table_edits, file_dash_edits = clean_source(source)
        after = audit_source(cleaned)
        if after.tables != before.tables or after.duplicate_ids != before.duplicate_ids:
            raise ValueError(f"{path}: cleanup changed structural invariants")
        if after.tables_missing_class or after.leading_list_dashes:
            raise ValueError(f"{path}: cleanup did not resolve all safe targets")
        if cleaned != source:
            path.write_bytes(cleaned.encode("utf-8"))
        table_edits += file_table_edits
        dash_edits += file_dash_edits

    if args.json:
        print(json.dumps({"files": json_report, "total": total.__dict__}, indent=2, ensure_ascii=False))
    else:
        print(f"\nChecked {len(paths)} files: {format_audit(Path('TOTAL'), total)}")
    if args.apply and not args.json:
        print(f"Applied {table_edits} table-class edits and {dash_edits} list-dash edits.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())