"""Apply the reviewed alt-text map to every image on the part pages.

The capture gave all 1,000+ manual drawings and glyphs their source file names
as alt text ("warn3", "d2na7105"), so a screen reader announced nonsense and
every link around an image was named after a file. tools/image_alt.json maps
each image to reviewed alt text and a kind:

  figure      a drawing worth enlarging - keeps its click-to-enlarge link
  icon        a small glyph in a text line or table cell (the Fn key, an
              indicator symbol, the attention hand) - unwrapped from its
              zoom link and given class="icon"
  decorative  layout junk - alt="" and, like an icon, no link

Every <img> also gets its intrinsic width and height so the page does not
jump as the lazy-loaded drawings arrive. Running it again changes nothing.

    python -m tools.reconcile_parts.image_alt --merge a.json b.json   # build tools/image_alt.json
    python -m tools.reconcile_parts.image_alt                          # report only
    python -m tools.reconcile_parts.image_alt --apply
"""
from __future__ import annotations

import argparse
from collections import Counter
import html
import json
from pathlib import Path
import re
import sys

from PIL import Image

PARTS_DIR = Path("web/templates/parts")
WEB_DIR = Path("web")
MAP_PATH = Path("tools/image_alt.json")
KINDS = ("figure", "icon", "decorative")

IMG_RE = re.compile(r"<img\b[^>]*?/?>", re.I)
ZOOM_RE = re.compile(
    r'<a\s+class="img-full"\s+href="(?P<href>[^"]+)"[^>]*>\s*(?P<img><img\b[^>]*?/?>)\s*</a>', re.I)
ATTR_RE = r'\s{name}="[^"]*"'


def load_map(path: Path = MAP_PATH) -> dict[str, dict[str, str]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    for src, entry in data.items():
        if entry.get("kind") not in KINDS:
            raise ValueError(f"{src}: unknown kind {entry.get('kind')!r}")
        if entry["kind"] != "decorative" and not entry.get("alt", "").strip():
            raise ValueError(f"{src}: empty alt for a {entry['kind']}")
    return data


def _attr(tag: str, name: str) -> str | None:
    match = re.search(rf'\s{name}="([^"]*)"', tag)
    return html.unescape(match.group(1)) if match else None


def _set_attr(tag: str, name: str, value: str) -> str:
    rendered = f' {name}="{html.escape(value, quote=True)}"'
    if re.search(ATTR_RE.format(name=name), tag):
        return re.sub(ATTR_RE.format(name=name), lambda _: rendered, tag, count=1)
    return re.sub(r"\s*/?>$", lambda m: rendered + m.group(0), tag, count=1)


def _add_class(tag: str, name: str) -> str:
    classes = (_attr(tag, "class") or "").split()
    if name in classes:
        return tag
    return _set_attr(tag, "class", " ".join(classes + [name]))


class Sizes:
    def __init__(self) -> None:
        self._cache: dict[str, tuple[int, int] | None] = {}

    def __call__(self, src: str) -> tuple[int, int] | None:
        if src not in self._cache:
            path = WEB_DIR / src.lstrip("/")
            try:
                with Image.open(path) as image:
                    self._cache[src] = image.size
            except OSError:
                self._cache[src] = None
        return self._cache[src]


def rewrite_img(tag: str, alt_map: dict, sizes: Sizes, counts: Counter) -> str:
    src = _attr(tag, "src") or ""
    entry = alt_map.get(src)
    new = tag
    if entry is None:
        counts["unmapped"] += 1
    else:
        new = _set_attr(new, "alt", entry["alt"] if entry["kind"] != "decorative" else "")
        if entry["kind"] in ("icon", "decorative"):
            new = _add_class(new, "icon")
    size = sizes(src)
    if size:
        new = _set_attr(_set_attr(new, "width", str(size[0])), "height", str(size[1]))
    if new != tag:
        counts["img updated"] += 1
    return new


def transform(text: str, alt_map: dict, sizes: Sizes | None = None) -> tuple[str, Counter]:
    sizes = sizes or Sizes()
    counts: Counter = Counter()
    head, sep, rest = text.partition("{% raw %}")
    if not sep:
        raise ValueError("missing {% raw %} block")
    inner, sep2, tail = rest.partition("{% endraw %}")

    def unwrap(match: re.Match) -> str:
        img = match.group("img")
        entry = alt_map.get(_attr(img, "src") or "")
        if entry and entry["kind"] in ("icon", "decorative") and match.group("href") == _attr(img, "src"):
            counts["zoom link removed"] += 1
            return img
        return match.group(0)

    inner = ZOOM_RE.sub(unwrap, inner)
    inner = IMG_RE.sub(lambda m: rewrite_img(m.group(0), alt_map, sizes, counts), inner)
    return head + sep + inner + sep2 + tail, counts


def merge(paths: list[Path], inventory: set[str] | None = None) -> dict:
    merged: dict = {}
    for path in paths:
        for src, entry in json.loads(path.read_text(encoding="utf-8")).items():
            if src in merged and merged[src] != entry:
                raise ValueError(f"{src}: conflicting entries in {path}")
            merged[src] = {"alt": entry.get("alt", "").strip(), "kind": entry.get("kind")}
    if inventory is not None and inventory - merged.keys():
        raise ValueError(f"unmapped images: {sorted(inventory - merged.keys())[:10]}")
    return dict(sorted(merged.items()))


def page_sources() -> set[str]:
    return {
        _attr(m.group(0), "src") or ""
        for path in PARTS_DIR.glob("*.html")
        for m in IMG_RE.finditer(path.read_text(encoding="utf-8"))
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("files", nargs="*", help="restrict to template basenames")
    parser.add_argument("--merge", nargs="+", type=Path, metavar="JSON",
                        help="combine reviewed shards into tools/image_alt.json and exit")
    parser.add_argument("--apply", action="store_true", help="write the changes")
    args = parser.parse_args(argv)

    if args.merge:
        merged = merge(args.merge, page_sources())
        MAP_PATH.write_text(json.dumps(merged, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        load_map(MAP_PATH)
        kinds = Counter(entry["kind"] for entry in merged.values())
        print(f"wrote {MAP_PATH} with {len(merged)} images: {dict(kinds)}")
        return 0

    alt_map = load_map()
    sizes = Sizes()
    paths = sorted(PARTS_DIR.glob("*.html"))
    if args.files:
        paths = [p for p in paths if p.name in set(args.files)]
    total: Counter = Counter()
    for path in paths:
        original = path.read_text(encoding="utf-8")
        updated, counts = transform(original, alt_map, sizes)
        total.update(counts)
        summary = ", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "no changes"
        print(f"{path.name}: {summary}")
        if args.apply and updated != original:
            path.write_text(updated, encoding="utf-8")
    print("\nTOTAL: " + ", ".join(f"{k} {v}" for k, v in sorted(total.items()))
          + ("" if args.apply else "  (report only; pass --apply to write)"))
    return 1 if total["unmapped"] else 0


if __name__ == "__main__":
    sys.exit(main())
