"""Print and validate headings in public Markdown and Jinja templates."""

from __future__ import annotations

import argparse
from html.parser import HTMLParser
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
MARKDOWN_PATHS = (
    ROOT / "README.md",
    ROOT / "parts.md",
)
CONTENT_GLOBS = (
    "docs/*.md",
    "web/templates/**/*.html",
    "web/static/**/*.md",
)
MARKDOWN_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


class HeadingParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.headings: list[tuple[int, int, str]] = []
        self._level: int | None = None
        self._line = 0
        self._text: list[str] = []

    def handle_starttag(self, tag: str, _attrs) -> None:
        if re.fullmatch(r"h[1-6]", tag):
            self._level = int(tag[1])
            self._line = self.getpos()[0]
            self._text = []

    def handle_data(self, data: str) -> None:
        if self._level is not None:
            self._text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self._level is None or tag != f"h{self._level}":
            return
        text = " ".join("".join(self._text).split())
        self.headings.append((self._line, self._level, text))
        self._level = None
        self._text = []


def content_paths() -> list[Path]:
    paths = [path for path in MARKDOWN_PATHS if path.exists()]
    for pattern in CONTENT_GLOBS:
        paths.extend(ROOT.glob(pattern))
    return sorted(set(paths))


def headings_for(path: Path) -> list[tuple[int, int, str]]:
    source = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".md":
        headings = []
        for line_number, line in enumerate(source.splitlines(), start=1):
            match = MARKDOWN_HEADING.match(line)
            if match:
                headings.append((line_number, len(match.group(1)), match.group(2)))
        return headings

    parser = HeadingParser()
    parser.feed(source)
    return parser.headings


def hierarchy_issues(headings: list[tuple[int, int, str]]) -> list[str]:
    issues = []
    h1_lines = [line for line, level, _text in headings if level == 1]
    if len(h1_lines) > 1:
        issues.append(f"multiple H1 headings at lines {', '.join(map(str, h1_lines))}")

    previous_level = 0
    for line, level, text in headings:
        if previous_level and level > previous_level + 1:
            issues.append(
                f"line {line}: H{previous_level} jumps to H{level} ({text!r})"
            )
        previous_level = level
    return issues


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="return a non-zero exit code when hierarchy issues are found",
    )
    args = parser.parse_args()

    issue_count = 0
    for path in content_paths():
        headings = headings_for(path)
        relative_path = path.relative_to(ROOT)
        print(f"\n{relative_path}")
        if not headings:
            print("  (no headings)")
        for line, level, text in headings:
            print(f"  {line:>5}  {'  ' * (level - 1)}H{level}  {text}")
        for issue in hierarchy_issues(headings):
            print(f"  ERROR: {issue}")
            issue_count += 1

    print(f"\nChecked {len(content_paths())} files; {issue_count} hierarchy issues.")
    return 1 if args.check and issue_count else 0


if __name__ == "__main__":
    raise SystemExit(main())