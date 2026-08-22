"""Normalisation, corrections and rendering of the generated Product Overview.

Run from the repository root with unittest, like test_pages.py.
"""

import csv
import filecmp
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from bs4 import BeautifulSoup

from tools import build_golden
from tools.reconcile_parts import specs
from tools.reconcile_parts.verify import check_file


ROOT = Path(__file__).resolve().parents[2]
PARTS_DIR = ROOT / "web" / "templates" / "parts"
GOLDEN = ROOT / "golden.csv"
INPUTS = {
    "macdat": ROOT / "macdat-specs-wide.csv",
    "products": ROOT / "products-site.csv",
    "extras": ROOT / "golden-extras.csv",
    "corrections": ROOT / "golden-corrections.csv",
}
SPEC_FIELDS = list(build_golden.SPEC_COLUMNS.values()) + build_golden.EXTRA_COLUMNS


def _site_rows() -> list[dict]:
    with patch.object(specs, "GOLDEN_PATH", GOLDEN):
        by_page = specs.load_variants()
    return [row for path in sorted(PARTS_DIR.glob("*.html")) for row in by_page[path.stem]]


class NormaliseTests(unittest.TestCase):
    def assertNormalises(self, column: str, raw: str, expected: str) -> None:
        self.assertEqual(build_golden.normalise(column, raw), expected)
        self.assertEqual(build_golden.normalise(column, expected), expected, "not idempotent")

    def test_processor_names_speeds_and_package(self) -> None:
        self.assertNormalises(
            "cpu",
            "CPU Type: Soldered TCP | Intel Pentium @100, 120, or 133MHz",
            "Intel Pentium, 100, 120 or 133 MHz (soldered TCP package)",
        )
        self.assertNormalises(
            "cpu",
            "CPU Type: MMC2 | - Intel Mobile Pentium II @300 or 333MHz | - Intel Mobile Celeron @300 or 366MHz",
            "Intel Mobile Pentium II, 300 or 333 MHz (MMC-2 module) | "
            "Intel Mobile Celeron, 300 or 366 MHz (MMC-2 module)",
        )
        self.assertNormalises(
            "cpu",
            'CPU Type: Unknown | Intel Pentium MMX "Tillamook" @200 or 233MHz',
            "Intel Pentium MMX (Tillamook), 200 or 233 MHz",
        )
        self.assertNormalises(
            "cpu",
            "CPU Type: Soldered TCP | Intel Pentium @100MHz (133MHz upgradeable)",
            "Intel Pentium, 100 MHz, upgradeable to 133 MHz (soldered TCP package)",
        )

    def test_a_guessed_package_is_not_stated(self) -> None:
        self.assertNotIn(
            "MMC",
            build_golden.normalise(
                "cpu", "CPU Type: MMC1 or Soldered BGA (I think) | - Intel Mobile Pentium III @500MHz"
            ),
        )

    def test_memory_reads_as_one_line_without_field_labels(self) -> None:
        self.assertNormalises(
            "ram",
            "Type: EDO, 1x 144-pin Slot | Standard: 8MB Soldered | Maximum: 72MB",
            "Standard 8 MB soldered; maximum 72 MB; EDO, 1 × 144-pin slot",
        )
        self.assertNormalises(
            "ram", "Type: EDO, 1x 144-pin slot | Standard: 32Mb | Maximum: 96MB",
            "Standard 32 MB; maximum 96 MB; EDO, 1 × 144-pin slot",
        )
        self.assertNormalises(
            "ram", "Type: 2x SIMM slots | Standard: Unknown | Maximum: 18MB",
            "Maximum 18 MB; 2 × SIMM slots",
        )
        self.assertEqual(
            build_golden.normalise("ram", "Type: Unknown | Standard: Unknown | Maximum: Unknown"), ""
        )

    def test_storage_asides_become_plain_statements_or_go(self) -> None:
        self.assertNormalises(
            "storage",
            '2.5" IDE | Requires Adapter: Sort of, has a cable inside | Standard: 810MB, 1.08GB, or 1.2GB',
            '2.5" IDE: 810 MB, 1.08 GB or 1.2 GB; drive connects through an internal cable',
        )
        self.assertNormalises(
            "storage", '2.5" IDE | Requires Adapter: I think so | Standard: 125MB', '2.5" IDE: 125 MB'
        )
        self.assertNormalises(
            "storage", '2.5" IDE | Requires Adapter: Yes | Standard: 540MB. 810MB, or 1.2GB',
            '2.5" IDE: 540 MB, 810 MB or 1.2 GB; drive adapter required',
        )

    def test_display_panels(self) -> None:
        self.assertNormalises(
            "display",
            '- 12.1" HPA/Passive Matrix LCD @800x600 | - 12.1" Active Matrix Color @800x600',
            '12.1" HPA passive matrix, 800 × 600 | 12.1" active matrix, 800 × 600',
        )
        self.assertNormalises(
            "display",
            '9.5" Passive Matrix Grayscale w/ Pen Touch Support @640x480',
            '9.5" passive matrix greyscale, 640 × 480, with pen input',
        )

    def test_wording_is_consistent(self) -> None:
        for raw in ("IBM BIOS w/ Easy Setup", "IBM BIOS with Easy Setup", "IBM with Easy Setup"):
            self.assertNormalises("bios", raw, "IBM BIOS with Easy-Setup")
        self.assertNormalises("bios", "IBM", "IBM BIOS")
        self.assertNormalises("main_battery", "Lithium Ion (3 or 6 cell)", "Lithium-ion (3- or 6-cell)")
        self.assertNormalises(
            "main_battery", "NiMH or Lithium Ion (Penitum only)", "NiMH or lithium-ion (Pentium models only)"
        )
        self.assertNormalises("media_drives", "None, external only", "None; external drives only")
        self.assertNormalises(
            "graphics", "Trident Cyber9382 | VRAM: 1MB", "Trident Cyber9382, 1 MB video memory"
        )
        self.assertNormalises(
            "audio", "Crystal CS4237B | - Stereo Speaker | - Microphone",
            "Crystal CS4237B with stereo speakers and microphone",
        )
        self.assertNormalises(
            "pc_cards", "2x PCMCIA Slots (2x Type II/1x Type III) | - Intel SE82365SL Controller",
            "2 × PCMCIA (2 × Type II or 1 × Type III) | Intel SE82365SL controller",
        )

    def test_ports_use_one_vocabulary_and_order(self) -> None:
        self.assertNormalises(
            "other_io",
            "- 1x Parallel | - 1x Serial | - 1x VGA Out | - 1x PS/2 | - 1x USB 1.x | - 1x S-Video Out "
            "| - 1x Line Out | - 1x Mic In | - 1x Line In | - Infrared",
            "Parallel | Serial | VGA out | S-Video out | PS/2 | USB 1.x | Microphone in | Line in "
            "| Line out | Infrared",
        )
        self.assertNormalises(
            "other_io",
            "- 1x Dock Connector | - 1x Proprietary Multimedia Connector (I believe this includes game "
            "port and composite in/out)",
            "Docking connector | Multimedia connector (proprietary)",
        )

    def test_guesses_and_unknowns_are_dropped(self) -> None:
        for column, raw in (
            ("release_date", "2000?"),
            ("chipset", "Unknown"),
            ("main_battery", "Unknown"),
            ("other_io", "Unknown"),
        ):
            with self.subTest(column=column, raw=raw):
                self.assertEqual(build_golden.normalise(column, raw), "")
        self.assertEqual(
            build_golden.normalise("cmos_battery", "- Lithium CMOS Battery | - Reserve Battery (would have been NiCad or NiMH)"),
            "Lithium CMOS battery | Reserve battery",
        )

    def test_every_source_value_normalises_idempotently(self) -> None:
        values: dict[str, set[str]] = {column: set() for column in SPEC_FIELDS}
        with INPUTS["macdat"].open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                for spec, column in build_golden.SPEC_COLUMNS.items():
                    values[column].add(row.get(spec, ""))
        with INPUTS["extras"].open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                for column in build_golden.EXTRA_COLUMNS:
                    values[column].add(row.get(column, ""))
        for column, raws in values.items():
            for raw in raws:
                once = build_golden.normalise(column, raw)
                with self.subTest(column=column, raw=raw):
                    self.assertEqual(build_golden.normalise(column, once), once)

    def test_published_values_carry_no_raw_survey_markers(self) -> None:
        markers = re.compile(
            r"@|\bType:|\bStandard:|\bMaximum:|Requires Adapter|CPU Type|VRAM:|\bw/|\b\d+x |\?"
            r"|\bI (?:think|believe)\b|\bunknown\b|\d(?:KB|MB|GB|MHz|GHz)\b|, or \d"
            r"|Easy Setup|Lithium Ion",
            re.IGNORECASE,
        )
        for row in _site_rows():
            for column in SPEC_FIELDS:
                with self.subTest(variant=row["variant"], column=column):
                    self.assertIsNone(markers.search(row[column]), row[column])
                    self.assertNotIn("Ultrabay", row[column])


class CorrectionsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.rows, cls.stats = build_golden.build(**INPUTS)
        with INPUTS["corrections"].open(encoding="utf-8", newline="") as handle:
            cls.corrections = list(csv.DictReader(handle))

    def test_every_correction_applies_and_cites_a_manual_page(self) -> None:
        self.assertEqual(self.stats["stale_corrections"], 0)
        self.assertEqual(self.stats["corrections"], len(self.corrections))
        for fix in self.corrections:
            with self.subTest(designator=fix["designator"], field=fix["field"]):
                self.assertIn(fix["field"], build_golden.SPEC_COLUMNS.values())
                # A manual page in the library, or an IBM announcement letter
                # where the library holds no manual for the machine.
                self.assertRegex(fix["evidence"], r"\.pdf p\.\d+|announcement letter Z[A-Z]\d{2}-\d{4}")
                self.assertNotIn(";", fix["evidence"])
                self.assertEqual(build_golden.normalise(fix["field"], fix["value"]), fix["value"])
                unchanged = build_golden.normalise(fix["field"], fix["was"]) == fix["value"]
                # A correction that keeps the survey's value is a confirmation, and
                # only earns its place by settling a recorded disagreement.
                if unchanged:
                    row = next(r for r in self.rows if r["designator"] == fix["designator"])
                    self.assertIn("settles", row["evidence"])

    def test_settled_conflicts_move_to_evidence(self) -> None:
        self.assertEqual(self.stats["conflicts"], 0)
        for designator in ("730T", "730TE"):
            row = next(r for r in self.rows if r["designator"] == designator)
            with self.subTest(designator=designator):
                self.assertEqual(row["conflicts"], "")
                self.assertRegex(row["evidence"], r"cpu: twbook\.pdf p\.5[56] .*settles cpu_speed")

    def test_a_stale_correction_is_reported_and_not_applied(self) -> None:
        with TemporaryDirectory(prefix="oldthinkpad-golden-test-") as directory:
            stale = Path(directory) / "corrections.csv"
            with stale.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, build_golden.CORRECTION_COLUMNS)
                writer.writeheader()
                writer.writerow({"designator": "560X", "field": "release_date", "was": "May 1995",
                                 "value": "January 1990", "evidence": "test.pdf p.1"})
            with patch("sys.stderr"):
                rows, stats = build_golden.build(**{**INPUTS, "corrections": stale})
        row = next(r for r in rows if r["designator"] == "560X")
        self.assertEqual(stats["stale_corrections"], 1)
        self.assertEqual(row["release_date"], "March 1997")

    def test_ibm_model_codes_use_zero_not_letter_o(self) -> None:
        codes = {c for row in self.rows for c in row["ibm_type_model_codes"].split(";") if c}
        self.assertIn("2640-B0U", codes)
        self.assertIn("9547-U0A", codes)
        self.assertEqual([c for c in codes if "O" in c.partition("-")[2]], [])

    def test_golden_csv_is_reproducible_from_its_inputs(self) -> None:
        with TemporaryDirectory(prefix="oldthinkpad-golden-test-") as directory:
            rebuilt = Path(directory) / "golden.csv"
            build_golden.write(self.rows, rebuilt)
            self.assertTrue(
                filecmp.cmp(rebuilt, GOLDEN, shallow=False),
                "golden.csv is out of date: run python tools/build_golden.py",
            )


class RenderTests(unittest.TestCase):
    variants = [
        {"variant": "IBM ThinkPad 900", "release_date": "May 1996", "cpu": "Intel Pentium, 100 MHz",
         "bios": "IBM BIOS", "other_io": "Parallel | Serial", "conflicts": "",
         "ibm_model_codes": "9546-100", "ibm_type_model_codes": "9546-100;9547-200;9547-201"},
        {"variant": "ThinkPad 900X", "release_date": "June 1997", "cpu": "Intel Pentium, 100 MHz",
         "bios": "IBM BIOS", "other_io": "Parallel | Serial | USB 1.x",
         "conflicts": "cpu_speed: macdat [100] vs ibm [66]",
         "ibm_model_codes": "9547-200", "ibm_type_model_codes": "9546-100;9547-200;9547-201"},
    ]

    def section(self, code: str = "9546", **kwargs) -> BeautifulSoup:
        return BeautifulSoup(specs.build_section(code, self.variants, " " * 8, **kwargs), "html.parser")

    def test_cells_use_lists_instead_of_line_breaks(self) -> None:
        self.assertEqual(specs._cell("Parallel | Serial"), "<ul><li>Parallel</li><li>Serial</li></ul>")
        self.assertEqual(specs._cell("Chips & Technologies 65545"), "Chips &amp; Technologies 65545")
        self.assertEqual(specs._cell(""), specs.EMPTY)
        self.assertNotIn("<br", specs.build_section("9546", self.variants, ""))

    def test_matrix_structure(self) -> None:
        soup = self.section()
        article = soup.select_one("article#product-overview")
        self.assertIsNotNone(article)
        table = article.select_one("table.spec-matrix")
        self.assertIsNotNone(table.find_parent(class_="table-scroll"))
        self.assertEqual(table.caption.get_text(strip=True), "Specifications by variant")
        self.assertEqual([th["scope"] for th in table.thead.find_all("th")], ["col"] * 3)
        rows = {tr.th.get_text(strip=True): tr for tr in table.tbody.find_all("tr")}
        self.assertTrue(all(tr.th["scope"] == "row" for tr in rows.values()))
        shared = rows["Processor"].find("td")
        self.assertEqual((shared["colspan"], shared["class"]), ("2", ["spec-common"]))
        self.assertEqual(len(rows["Released"].find_all("td")), 2)
        self.assertEqual(len(rows["Ports"].select("td > ul > li")), 5)
        self.assertNotIn("Chipset", rows)

    def test_intro_is_short_and_conflicts_sit_in_the_body(self) -> None:
        soup = self.section()
        body = soup.select_one("article > div.page-body")
        intro = body.find("p", class_="custom-intro")
        self.assertIs(body.find(True), intro)
        self.assertLess(len(intro.get_text()), 220)
        self.assertNotIn("usually change", intro.get_text())
        callout = body.select_one("p.callout.callout-note")
        self.assertIn("Sources disagree:", callout.get_text())
        self.assertIn("the survey gives 100 MHz, IBM's product record 66 MHz", callout.get_text())
        self.assertIsNone(soup.select_one("div.callouts"))

    def test_model_codes_cover_every_machine_type_on_the_page(self) -> None:
        details = self.section().select_one("details.model-codes")
        self.assertIn("3 models of machine types 9546 and 9547", details.summary.get_text())
        self.assertIsNotNone(details.table.find_parent(class_="table-scroll"))
        rows = [tr.get_text(" ", strip=True) for tr in details.tbody.find_all("tr")]
        self.assertEqual(rows, ["ThinkPad 900 9546-100", "ThinkPad 900X 9547-200",
                                "Variant not recorded 9547-201"])
        single = self.section(code="2640")
        self.assertIsNone(single.select_one("details.model-codes"))

    def test_single_variant_wording(self) -> None:
        soup = BeautifulSoup(specs.build_section("2603", self.variants[:1], ""), "html.parser")
        self.assertEqual(soup.caption.get_text(strip=True), "ThinkPad 900 specifications")
        self.assertNotIn("spec-common", str(soup))
        self.assertNotIn("variants", soup.find("p", class_="custom-intro").get_text())

    def test_variants_are_grouped_by_page_including_second_machine_types(self) -> None:
        with patch.object(specs, "GOLDEN_PATH", GOLDEN):
            by_page = specs.load_variants()
        designators = {page: [row["designator"] for row in rows] for page, rows in by_page.items()}
        self.assertIn("760L", designators["9546"])
        self.assertIn("770Z", designators["9548"])
        self.assertIn("N33SX(12MHZ)", designators["8551"])
        for page in ("8551", "9546", "9548"):
            self.assertEqual(len(designators[page]), len(set(designators[page])))

    def test_page_types_match_the_page_titles(self) -> None:
        for path in sorted(PARTS_DIR.glob("*.html")):
            title = re.search(r"\(MT ([\d /]+)\)", path.read_text(encoding="utf-8"))
            with self.subTest(page=path.stem):
                self.assertIsNotNone(title)
                self.assertEqual(set(specs.page_types(path.stem)), set(title.group(1).split(" / ")))


class ApplyTests(unittest.TestCase):
    heading = '<h2 class="doc-content-heading">Service Reference</h2>\n'
    source = ('<p class="mt-source"><a href="/static/pdf/twbook.pdf#page=39" target="_blank" '
              'rel="noopener">Source: PSREF, p.39</a></p>')

    def test_crossref_source_line_survives_regeneration(self) -> None:
        old = (
            '        <article class="doc-section" id="product-overview">\n'
            '          <h3 class="doc-section-title">Product Overview</h3>\n'
            f"          {self.source}\n"
            "          <div class=\"page-body\">old</div>\n"
            "        </article>\n"
        )
        with TemporaryDirectory(prefix="oldthinkpad-overview-test-") as directory:
            path = Path(directory) / "2640.html"
            path.write_text(self.heading + specs.OVERVIEW_OPEN + "\n" + old + "</section>\n",
                            encoding="utf-8")
            with patch.object(specs, "PARTS_DIR", Path(directory)):
                specs.apply_to("2640", RenderTests.variants)
                first = path.read_text(encoding="utf-8")
                specs.apply_to("2640", RenderTests.variants)
                self.assertEqual(path.read_text(encoding="utf-8"), first)
        self.assertEqual(first.count('class="mt-source"'), 1)
        self.assertIn(f"</h3>\n          {self.source}\n          <div class=\"page-body\">", first)
        self.assertNotIn(">old<", first)

    def test_restructured_layout_is_kept(self) -> None:
        # restructure.py leaves articles at column 0 under an indented group line,
        # and crossref.py indents its line two spaces from the article.
        old = (
            '                <section class="doc-group" id="group-overview">\n'
            '<article class="doc-section" id="product-overview">\n'
            '          <h3 class="doc-section-title">Product Overview</h3>\n'
            f"  {self.source}\n"
            "          <div class=\"page-body\">old</div>\n"
            "        </article>\n"
            "        </section>\n"
        )
        with TemporaryDirectory(prefix="oldthinkpad-overview-test-") as directory:
            path = Path(directory) / "2640.html"
            path.write_text(self.heading + old, encoding="utf-8")
            with patch.object(specs, "PARTS_DIR", Path(directory)):
                specs.apply_to("2640", RenderTests.variants)
            output = path.read_text(encoding="utf-8")
        self.assertIn(
            '                <section class="doc-group" id="group-overview">\n'
            '<article class="doc-section" id="product-overview">\n',
            output,
        )
        self.assertIn(f"</h3>\n  {self.source}\n", output)
        self.assertTrue(output.endswith("</article>\n        </section>\n"))

    def test_regenerating_every_page_is_valid_and_idempotent(self) -> None:
        def errors(path: Path) -> set[str]:
            # Other sections are edited independently; only errors the overview
            # introduces count, and line numbers move with its length.
            return {re.sub(r":\d+:", ":", error) for error in check_file(path)}

        with TemporaryDirectory(prefix="oldthinkpad-overview-test-") as directory:
            copy = Path(directory) / "parts"
            shutil.copytree(PARTS_DIR, copy)
            pages = sorted(copy.glob("*.html"))
            before = {path.name: errors(path) for path in pages}
            with patch.object(specs, "PARTS_DIR", copy), patch.object(specs, "GOLDEN_PATH", GOLDEN):
                by_page = specs.load_variants()
                for path in pages:
                    specs.apply_to(path.stem, by_page[path.stem])
                first = {path.name: path.read_text(encoding="utf-8") for path in pages}
                for path in pages:
                    specs.apply_to(path.stem, by_page[path.stem])
            for path in pages:
                text = path.read_text(encoding="utf-8")
                with self.subTest(page=path.name):
                    self.assertEqual(text, first[path.name])
                    self.assertLessEqual(errors(path), before[path.name])
                    soup = BeautifulSoup(text.partition("{% raw %}")[2], "html.parser")
                    self.assertEqual(len(soup.select("section#group-overview")), 1)
                    overview = soup.select("article#product-overview")
                    self.assertEqual(len(overview), 1)
                    self.assertIsNone(overview[0].find("br"))
                    for table in overview[0].find_all("table"):
                        self.assertIsNotNone(table.find_parent(class_="table-scroll"))
                    self.assertEqual([tag["id"] for tag in overview[0].select("[id]")], [])


if __name__ == "__main__":
    unittest.main()
