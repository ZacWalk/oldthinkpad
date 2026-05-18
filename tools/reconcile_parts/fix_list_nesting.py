"""Move directly nested lists inside their preceding list items."""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path


@dataclass
class ListNode:
    tag: str
    start: int
    parent: "ListNode | None"
    children: list["ListNode"] = field(default_factory=list)
    close_start: int | None = None
    end: int | None = None


class ListParser(HTMLParser):
    def __init__(self, source: str) -> None:
        super().__init__(convert_charrefs=False)
        self.source = source
        self.line_offsets = [0]
        for index, character in enumerate(source):
            if character == "\n":
                self.line_offsets.append(index + 1)
        self.stack: list[ListNode] = []
        self.nodes: list[ListNode] = []

    def source_offset(self) -> int:
        line, column = self.getpos()
        return self.line_offsets[line - 1] + column

    def handle_starttag(self, tag: str, _attrs) -> None:
        if tag not in {"ul", "ol", "li"}:
            return
        parent = self.stack[-1] if self.stack else None
        node = ListNode(tag=tag, start=self.source_offset(), parent=parent)
        if parent:
            parent.children.append(node)
        self.nodes.append(node)
        self.stack.append(node)

    def handle_endtag(self, tag: str) -> None:
        if tag not in {"ul", "ol", "li"}:
            return
        if not self.stack or self.stack[-1].tag != tag:
            raise ValueError(f"unbalanced </{tag}> at line {self.getpos()[0]}")
        node = self.stack.pop()
        node.close_start = self.source_offset()
        node.end = self.source.index(">", node.close_start) + 1


def repair(path: Path, expected: int | None = None, check: bool = False) -> int:
    source = path.read_text(encoding="utf-8")
    parser = ListParser(source)
    parser.feed(source)
    if parser.stack:
        raise ValueError(f"{path}: unclosed list tags")

    repairs: list[tuple[ListNode, ListNode]] = []
    for nested in parser.nodes:
        if nested.tag not in {"ul", "ol"} or not nested.parent:
            continue
        parent = nested.parent
        if parent.tag not in {"ul", "ol"}:
            continue
        child_index = parent.children.index(nested)
        if child_index == 0 or parent.children[child_index - 1].tag != "li":
            raise ValueError(f"{path}: nested <{nested.tag}> has no preceding <li>")
        repairs.append((parent.children[child_index - 1], nested))

    if expected is not None and len(repairs) != expected:
        raise ValueError(f"{path}: expected {expected} repairs, found {len(repairs)}")
    if check or not repairs:
        return len(repairs)

    edits: list[tuple[int, int, str]] = []
    for item, nested in repairs:
        if item.close_start is None or item.end is None or nested.end is None:
            raise ValueError(f"{path}: incomplete list tag positions")
        closing_tag = source[item.close_start:item.end]
        edits.append((item.close_start, item.end, ""))
        edits.append((nested.end, nested.end, closing_tag))

    for start, end, replacement in sorted(edits, reverse=True):
        source = source[:start] + replacement + source[end:]
    path.write_text(source, encoding="utf-8", newline="")
    return len(repairs)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--expected", type=int)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    count = repair(args.path, expected=args.expected, check=args.check)
    action = "found" if args.check else "repaired"
    print(f"{args.path}: {action} {count} directly nested lists")
    return 1 if args.check and count else 0


if __name__ == "__main__":
    raise SystemExit(main())