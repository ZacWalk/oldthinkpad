"""Tests for the section -> manual page cross-reference. Run from the repository root."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools.reconcile_parts import crossref
from tools.reconcile_parts.crossref import Link


def article(section_id: str, title: str) -> str:
    return (f'<article class="doc-section" id="{section_id}"><h3 class="doc-section-title">{title} '
            f'<a class="anchor-link" href="#{section_id}">#</a></h3></article>')


INDEX = {"documents": [{
    "filename": "omnibus.pdf",
    "page_texts": [{"page": n, "chars": 500, "text": "", "mt_codes": [], "is_toc": False}
                   for n in range(1, 41)],
    "bookmarks": [
        {"level": 1, "title": "Introduction", "page": 1},
        {"level": 1, "title": "ThinkPad 340x (IBM 2610)", "page": 10},
        {"level": 2, "title": "General Checkout", "page": 11},
        {"level": 1, "title": "ThinkPad 701C/701CS", "page": 20},
        {"level": 2, "title": "General Checkout", "page": 21},
        {"level": 1, "title": "Common Devices Checkout", "page": 30},
        {"level": 2, "title": "Keyboard Checkout", "page": 31},
    ],
}]}


class ChapterAwareLinkTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = TemporaryDirectory(prefix="oldthinkpad-crossref-test-")
        parts = Path(self.directory.name)
        for code in ("2610", "2630"):
            (parts / f"{code}.html").write_text(
                "{% raw %}" + article("product-overview", "Product Overview Matrix")
                + article("general-checkout", "General Checkout")
                + article("keyboard-checkout", "Keyboard Checkout") + "{% endraw %}",
                encoding="utf-8")
        patches = (patch.object(crossref, "PARTS_DIR", parts),
                   patch.object(crossref, "load_model_names",
                                return_value={"2610": ["340", "345"], "2630": ["701"]}))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.directory.cleanup)

    def links(self, code: str) -> dict:
        chapters = crossref.chapter_owners(INDEX, ["2610", "2630"])
        found = crossref.section_page_links(code, [Link(code, "omnibus.pdf", 50, "")], INDEX, chapters)
        return {section: hits[0]["page"] for section, hits in found.items()}

    def test_repeated_headings_resolve_to_the_machines_own_chapter(self) -> None:
        self.assertEqual(self.links("2610")["general-checkout"], 11)
        self.assertEqual(self.links("2630")["general-checkout"], 21)

    def test_identical_380_bookmarks_do_not_link_an_early_figure_to_the_xd(self) -> None:
        figure = '<a class="img-full"><img src="/static/images/parts/1ad943ad3831.gif"></a>'
        early = article("early-case", "Front View").replace("</article>", figure + "</article>")
        page = crossref.PARTS_DIR / "2635.html"
        page.write_text("{% raw %}" + early + article("other-case", "Front View") + "{% endraw %}",
                        encoding="utf-8")
        docs = [Link("2635", "38xhmm.pdf", 150, ""), Link("2635", "tpvol3.pdf", 80, "")]
        index = {"documents": [{"filename": d.filename, "page_texts": [],
                                "bookmarks": [{"title": "Front View", "page": n}]}
                               for d, n in zip(docs, (112, 261))]}
        found = crossref.section_page_links("2635", docs, index)
        self.assertEqual([(h["pdf"], h["page"]) for h in found["early-case"]], [("tpvol3.pdf", 261)])
        self.assertEqual(found["other-case"][0]["pdf"], "38xhmm.pdf")

    def test_shared_chapters_stay_open_and_the_overview_is_never_linked(self) -> None:
        for code in ("2610", "2630"):
            with self.subTest(code=code):
                links = self.links(code)
                self.assertEqual(links["keyboard-checkout"], 31)
                self.assertNotIn("product-overview", links)

    def test_chapter_owners_use_codes_and_model_names(self) -> None:
        owners = [sorted(o) for _, _, o in crossref.chapter_owners(INDEX, ["2610", "2630"])["omnibus.pdf"]]
        self.assertEqual(owners, [[], ["2610"], ["2630"], []])

    def test_nested_chapters_and_other_machine_types(self) -> None:
        nested = {"documents": [{
            "filename": "omnibus.pdf",
            "page_texts": INDEX["documents"][0]["page_texts"],
            "bookmarks": [
                {"level": 1, "title": "Hardware Maintenance Manual", "page": 1},
                {"level": 2, "title": "ThinkPad 340x (IBM 2610)", "page": 10},
                {"level": 3, "title": "General Checkout", "page": 11},
                {"level": 2, "title": "ThinkPad 350, PS/Note 425 (2618)", "page": 20},
                {"level": 3, "title": "General Checkout", "page": 21},
                {"level": 2, "title": "ThinkPad 701C/701CS", "page": 30},
                {"level": 3, "title": "General Checkout", "page": 31},
            ],
        }]}
        chapters = crossref.chapter_owners(nested, ["2610", "2630"])["omnibus.pdf"]
        self.assertEqual([sorted(o) for _, _, o in chapters], [["2610"], ["other machine type"], ["2630"]])
        found = crossref.section_page_links("2630", [Link("2630", "omnibus.pdf", 50, "")], nested,
                                            {"omnibus.pdf": chapters})
        self.assertEqual(found["general-checkout"][0]["page"], 31)
        self.assertNotIn(21, [hit["page"] for hit in found["general-checkout"]])

    def test_unnamed_chapter_of_another_machine_is_not_shared(self) -> None:
        dock = {"documents": [{
            "filename": "omnibus.pdf",
            "page_texts": INDEX["documents"][0]["page_texts"],
            "bookmarks": [
                {"level": 1, "title": "ThinkPad 340x (IBM 2610)", "page": 10},
                {"level": 1, "title": "ThinkPad 701C/701CS", "page": 20},
                {"level": 1, "title": "ThinkPad SelectaDock Docking", "page": 30},
                {"level": 2, "title": "General Checkout", "page": 31},
                {"level": 2, "title": "Parts Listing SelectaDock (3547)", "page": 35},
                {"level": 1, "title": "Common Devices Checkout", "page": 38},
                {"level": 2, "title": "Keyboard Checkout", "page": 39},
            ],
        }]}
        chapters = crossref.chapter_owners(dock, ["2610", "2630"])["omnibus.pdf"]
        self.assertEqual([sorted(o) for _, _, o in chapters],
                         [["2610"], ["2630"], ["other machine type"], []])
        found = crossref.section_page_links("2630", [Link("2630", "omnibus.pdf", 50, "")], dock,
                                            {"omnibus.pdf": chapters})
        self.assertNotIn("general-checkout", found)
        self.assertEqual(found["keyboard-checkout"][0]["page"], 39)


if __name__ == "__main__":
    unittest.main()
