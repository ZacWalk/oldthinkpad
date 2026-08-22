"""Tests for the image alt-text applier. Run from the repository root with unittest."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.reconcile_parts.image_alt import load_map, merge, transform

ICON = "/static/images/parts/icon.gif"
FIGURE = "/static/images/parts/figure.gif"
SPACER = "/static/images/parts/spacer.gif"
ALT_MAP = {
    ICON: {"alt": "Fn key", "kind": "icon"},
    FIGURE: {"alt": 'Exploded view of the "Butterfly" keyboard & frame', "kind": "figure"},
    SPACER: {"alt": "", "kind": "decorative"},
}


def page(body: str) -> str:
    return "{% block title %}Test{% endblock %}\n{% raw %}\n" + body + "\n{% endraw %}\n"


def zoom(src: str, alt: str) -> str:
    return (f'<a class="img-full" href="{src}" target="_blank" rel="noopener">'
            f'<img loading="lazy" decoding="async" alt="{alt}" src="{src}" /></a>')


def sizes(_src: str) -> tuple[int, int]:
    return (40, 20)


class ImageAltTests(unittest.TestCase):
    def test_figures_keep_their_zoom_link_with_real_alt_text(self) -> None:
        output, counts = transform(page(f"<p>{zoom(FIGURE, 'd2na7105')}</p>"), ALT_MAP, sizes)
        self.assertIn('<a class="img-full" href="/static/images/parts/figure.gif"', output)
        self.assertIn('alt="Exploded view of the &quot;Butterfly&quot; keyboard &amp; frame"', output)
        self.assertIn('width="40" height="20" />', output)
        self.assertEqual(counts["zoom link removed"], 0)

    def test_icons_and_decorative_images_lose_the_zoom_link(self) -> None:
        output, counts = transform(
            page(f"<p>Press {zoom(ICON, 'c73pifn')} then {zoom(SPACER, 'blank')}</p>"), ALT_MAP, sizes)
        self.assertNotIn("img-full", output)
        self.assertIn('alt="Fn key" src="/static/images/parts/icon.gif" class="icon"', output)
        self.assertIn('alt="" src="/static/images/parts/spacer.gif" class="icon"', output)
        self.assertEqual(counts["zoom link removed"], 2)

    def test_unmapped_images_are_counted_and_left_alone(self) -> None:
        source = page('<img alt="x" src="/static/images/parts/unknown.gif" />')
        output, counts = transform(source, ALT_MAP, lambda _src: None)
        self.assertEqual(output, source)
        self.assertEqual(counts["unmapped"], 1)

    def test_applying_twice_changes_nothing(self) -> None:
        once, _ = transform(page(f"{zoom(ICON, 'c73pifn')} {zoom(FIGURE, 'x')}"), ALT_MAP, sizes)
        twice, counts = transform(once, ALT_MAP, sizes)
        self.assertEqual(twice, once)
        self.assertEqual(counts["img updated"], 0)

    def test_merge_requires_every_image_and_rejects_conflicts(self) -> None:
        with TemporaryDirectory(prefix="oldthinkpad-alt-test-") as directory:
            first, second = Path(directory) / "a.json", Path(directory) / "b.json"
            first.write_text(json.dumps({ICON: ALT_MAP[ICON]}), encoding="utf-8")
            second.write_text(json.dumps({FIGURE: ALT_MAP[FIGURE]}), encoding="utf-8")
            self.assertEqual(set(merge([first, second], {ICON, FIGURE})), {ICON, FIGURE})
            with self.assertRaisesRegex(ValueError, "unmapped images"):
                merge([first], {ICON, FIGURE})
            second.write_text(json.dumps({ICON: {"alt": "Other", "kind": "icon"}}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "conflicting"):
                merge([first, second])

    def test_map_validation(self) -> None:
        with TemporaryDirectory(prefix="oldthinkpad-alt-test-") as directory:
            path = Path(directory) / "map.json"
            path.write_text(json.dumps({FIGURE: {"alt": " ", "kind": "figure"}}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "empty alt"):
                load_map(path)


class ImageAltMapTests(unittest.TestCase):
    def test_committed_map_is_valid_when_present(self) -> None:
        path = Path("tools/image_alt.json")
        if not path.exists():
            self.skipTest("tools/image_alt.json has not been generated yet")
        alt_map = load_map(path)
        for src, entry in alt_map.items():
            with self.subTest(src=src):
                self.assertTrue((Path("web") / src.lstrip("/")).is_file())
                self.assertNotIn('"', entry["alt"])


if __name__ == "__main__":
    unittest.main()
