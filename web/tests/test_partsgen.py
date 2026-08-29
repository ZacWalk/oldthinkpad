"""Generator rules that are easy to regress. Run from the repository root with unittest."""

import unittest

from tools.partsgen import blocks as B
from tools.partsgen import specs
from tools.partsgen.layout import analyse
from tools.partsgen.lookups import code_patterns
from tools.partsgen.manual import ManualPart, Section, _matches, _wanted
from tools.partsgen.pdf import Span, clean_text, document, smart_quotes
from tools.partsgen.sources import Part
from tools.partsgen.svg import INK_HEX, PAPER_HEX, _shade


def span(text: str, x0: float = 0.0, **extra) -> Span:
    base = dict(x0=x0, y0=0.0, x1=x0 + 5 * len(text), y1=10.0, baseline=8.0, font="Helvetica",
                size=8.0, bold=False, italic=False, color=0)
    return Span(text=text, **{**base, **extra})


class TextTests(unittest.TestCase):
    def test_bookmaster_and_symbol_glyphs(self) -> None:
        self.assertEqual(clean_text("\x9f", "BookMasterGothic-Roman"), "•")
        self.assertEqual(clean_text("IBM\uf6da", "BookMasterSymbol-Regular"), "IBM®")
        self.assertEqual(clean_text("ThinkPad\uf8ea", "Symbol"), "ThinkPad™")

    def test_lost_quotes_are_restored_from_context(self) -> None:
        spans = [span("Go to \ufffdSuspend Mode\ufffd on page 34")]
        smart_quotes(spans)
        self.assertEqual(spans[0].text, "Go to “Suspend Mode” on page 34")

    def test_reverse_video_markers_become_callouts(self) -> None:
        legend = [s.callout for s in document("tpvol2.pdf").page(69).spans if s.callout]
        self.assertEqual(legend[:11], [str(n) for n in range(1, 12)])  # .1ð/ is callout 10

    def test_line_end_hyphenation_uses_the_manuals_own_words(self) -> None:
        def joined(first: str, second: str, words: set) -> str:
            para = B.Para([B.Run(first)], 1, 0.0, 8.0, 8.0)
            para.extend(B.Row([span(second, baseline=18.0)]), 1, words)
            return para.text
        self.assertEqual(joined("if pos-", "sible.", {"possible"}), "if possible.")
        self.assertEqual(joined("run the self-", "test", {"selftest", "self-test"}), "run the self-test")
        self.assertEqual(joined("Diskette-", "Eject Button", {"disketteeject"}), "Diskette-Eject Button")


class LayoutTests(unittest.TestCase):
    def test_flowcharts_need_bold_step_boxes(self) -> None:
        kinds = lambda name, number: {getattr(i, "kind", "row") for i in analyse(document(name).page(number)).items}
        self.assertIn("flow", kinds("tpvol1.pdf", 37))
        self.assertNotIn("flow", kinds("tpvol2.pdf", 65))  # a boxed "340" label in a drawing

    def test_line_drawn_board_is_a_figure_not_a_table(self) -> None:
        items = analyse(document("tpvol2.pdf").page(71)).items
        self.assertNotIn("table", {getattr(i, "kind", "row") for i in items})

    def test_parts_numbers_follow_the_content_stream(self) -> None:
        doc = document("tpvol2.pdf")
        builder = B.Builder(doc.body_size, doc=doc)
        for item in analyse(doc.page(74)).items:
            builder.feed(item, 74)
        rows = {B.plain(r.runs): r.frus for b in builder.blocks if isinstance(b, B.PartsTable) for r in b.rows}
        self.assertEqual(rows["AC Adapter"], ["84G6679"])
        self.assertEqual(rows["DC Plug"], ["85G6664"])
        self.assertEqual(rows["IC DRAM Card (See options)"], [])

    def test_body_type_parts_list_under_a_parts_heading(self) -> None:
        doc = document("ibm-service-manual-thinkpad770series.pdf")
        builder = B.Builder(doc.body_size, doc=doc)
        for number in (123, 124):
            for item in analyse(doc.page(number)).items:
                builder.feed(item, number)
        rows = {B.plain(r.runs): r for b in builder.blocks if isinstance(b, B.PartsTable) for r in b.rows}
        self.assertEqual((rows["Standby Battery"].index, rows["Standby Battery"].frus), ("4", ["12J0428"]))
        self.assertEqual(rows["-For 770E/770ED/770X"].frus, ["05K9364"])
        self.assertNotIn("PARTS LIST", rows)  # the running head on every parts page


class ManualTests(unittest.TestCase):
    def test_bookmarks_match_their_headings(self) -> None:
        self.assertTrue(_matches("System (Rear View)", "Rear View"))
        self.assertTrue(_matches("Safety Notices (Multi-lingual Translations)", "Safety Notices (Multi-lingual"))
        self.assertFalse(_matches("1050 Standby Battery", "1040 IC DRAM Card"))

    def test_shared_chapters_drop_only_whole_model_sections(self) -> None:
        part = Part("tpvol2.pdf", "test", models=("355",))
        self.assertFalse(_wanted("Removals Models 370C, 750x, 755C, 755Cs", part, 2))
        self.assertTrue(_wanted("System - Front View (750, 750Cx, 755Cx, 370C, 360x, 355x)", part, 2))
        self.assertTrue(_wanted("1085 Bezel (360x)", part, 3))  # shares its steps with 1080
        self.assertFalse(_wanted("Laser Compliance Statement", part, 1))


class OutputTests(unittest.TestCase):
    def test_error_code_notation(self) -> None:
        self.assertEqual(code_patterns("191XX"), ["191XX"])
        self.assertEqual(code_patterns("0001 XX XX (not listed above)"), ["0001XXXX"])
        self.assertEqual(code_patterns("301, 303, 3XX (301: Keyboard error.)"), ["301", "303", "3XX"])
        self.assertEqual(code_patterns("201–203"), ["201..203"])
        self.assertEqual(code_patterns("163 (Time and Date was not set.)"), ["163"])
        self.assertEqual(code_patterns("I9990301 I9990302 I9990305"), ["I9990301", "I9990302", "I9990305"])

    def test_drawings_are_recoloured_for_the_dark_theme(self) -> None:
        self.assertEqual(_shade(1, 1, 1), PAPER_HEX)
        self.assertEqual(_shade(0.137, 0.122, 0.125), INK_HEX)  # IBM's black ink
        grey = int(_shade(0.5, 0.5, 0.5)[1:3], 16)
        self.assertTrue(int(PAPER_HEX[1:3], 16) < grey < int(INK_HEX[1:3], 16))

    def test_manual_overview_tables_stand_in_for_missing_specs(self) -> None:
        def cell(text: str, header: bool = False) -> B.Cell:
            return B.Cell([B.Para([B.Run(text)], 1, 0.0, 8.0, 8.0)], header=header)

        def overview(title: str, cpu: str) -> Section:
            rows = [[cell("Feature", True), cell("Description", True)],
                    [cell("Processor (MHz)"), cell(cpu)],
                    [cell("Bus Architecture"), cell("Micro Channel")],
                    [cell("")]]
            return Section(title, 1, 1, blocks=[B.Table(rows, 1, 1, 2)])

        part = ManualPart(None, None, 1, 1, [overview("Product Overview (P70)", "386 20-MHz"),
                                             overview("Product Overview (P75)", "486 33-MHz"),
                                             Section("General Checkout", 1, 1)])
        rows, fields = specs.overview([part], "PS/2 P70 and P75")
        self.assertEqual([r["variant"] for r in rows], ["P70", "P75"])
        html = specs.matrix(rows, fields)
        self.assertIn('<td colspan="2" class="spec-common">Micro Channel</td>', html)
        self.assertIn("<td>486 33-MHz</td>", html)


if __name__ == "__main__":
    unittest.main()
