"""Generator rules that are easy to regress. Run from the repository root with unittest."""

import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from tools.partsgen import blocks as B
from tools.partsgen import specs
from tools.partsgen.layout import analyse
from tools.partsgen.lookups import code_patterns, fru_rows
from tools.partsgen.manual import ManualPart, Section, _matches, _wanted
from tools.partsgen.pdf import Span, clean_text, document, smart_quotes
from tools.partsgen.sources import Part
from tools.partsgen.svg import INK_HEX, PAPER_HEX, _shade


def span(text: str, x0: float = 0.0, **extra) -> Span:
    base = dict(
        x0=x0,
        y0=0.0,
        x1=x0 + 5 * len(text),
        y1=10.0,
        baseline=8.0,
        font="Helvetica",
        size=8.0,
        bold=False,
        italic=False,
        color=0,
    )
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
        self.assertEqual(
            legend[:11], [str(n) for n in range(1, 12)]
        )  # .1ð/ is callout 10

    def test_line_end_hyphenation_uses_the_manuals_own_words(self) -> None:
        def joined(first: str, second: str, words: set) -> str:
            para = B.Para([B.Run(first)], 1, 0.0, 8.0, 8.0)
            para.extend(B.Row([span(second, baseline=18.0)]), 1, words)
            return para.text

        self.assertEqual(joined("if pos-", "sible.", {"possible"}), "if possible.")
        self.assertEqual(
            joined("run the self-", "test", {"selftest", "self-test"}),
            "run the self-test",
        )
        self.assertEqual(
            joined("Diskette-", "Eject Button", {"disketteeject"}),
            "Diskette-Eject Button",
        )


class LayoutTests(unittest.TestCase):
    def test_flowcharts_need_bold_step_boxes(self) -> None:
        kinds = lambda name, number: {
            getattr(i, "kind", "row")
            for i in analyse(document(name).page(number)).items
        }
        self.assertIn("flow", kinds("tpvol1.pdf", 37))
        self.assertNotIn(
            "flow", kinds("tpvol2.pdf", 65)
        )  # a boxed "340" label in a drawing

    def test_line_drawn_board_is_a_figure_not_a_table(self) -> None:
        items = analyse(document("tpvol2.pdf").page(71)).items
        self.assertNotIn("table", {getattr(i, "kind", "row") for i in items})

    def test_parts_numbers_follow_the_content_stream(self) -> None:
        doc = document("tpvol2.pdf")
        builder = B.Builder(doc.body_size, doc=doc)
        for item in analyse(doc.page(74)).items:
            builder.feed(item, 74)
        rows = {
            B.plain(r.runs): r.frus
            for b in builder.blocks
            if isinstance(b, B.PartsTable)
            for r in b.rows
        }
        self.assertEqual(rows["AC Adapter"], ["84G6679"])
        self.assertEqual(rows["DC Plug"], ["85G6664"])
        self.assertEqual(rows["IC DRAM Card (See options)"], [])

    def test_body_type_parts_list_under_a_parts_heading(self) -> None:
        doc = document("ibm-service-manual-thinkpad770series.pdf")
        builder = B.Builder(doc.body_size, doc=doc)
        for number in (123, 124):
            for item in analyse(doc.page(number)).items:
                builder.feed(item, number)
        rows = {
            B.plain(r.runs): r
            for b in builder.blocks
            if isinstance(b, B.PartsTable)
            for r in b.rows
        }
        self.assertEqual(
            (rows["Standby Battery"].index, rows["Standby Battery"].frus),
            ("4", ["12J0428"]),
        )
        self.assertEqual(rows["-For 770E/770ED/770X"].frus, ["05K9364"])
        self.assertNotIn("PARTS LIST", rows)  # the running head on every parts page

    def test_stacked_tables_keep_the_text_between_them(self) -> None:
        items = analyse(document("vol4hmm.pdf").page(131)).items
        kinds = [getattr(i, "kind", "row") for i in items]
        first, last = kinds.index("table"), len(kinds) - 1 - kinds[::-1].index("table")
        self.assertLess(first, last)
        between = items[first + 1 : last]
        self.assertIn(
            "• For 3-pin power cords:", [getattr(i, "text", "") for i in between]
        )
        # The Note's bottom rule is drawn with the table below it.
        note = next(i for i in between if getattr(i, "kind", "") == "box")
        self.assertIn("compliance.", [s.text.strip() for s in note.spans])

    def test_one_legend_number_keeps_both_its_labels(self) -> None:
        # The 3546 indicators set "Docked" above and "Power On" below number 1.
        items = analyse(document("tpvol1.pdf").page(464)).items
        self.assertIn("[1] Docked / Power On", [getattr(i, "text", "") for i in items])

    def test_parts_rows_survive_wrapping_and_repeated_numbers(self) -> None:
        def row(y: float, *cells: tuple[float, str]) -> tuple[B.Row, int]:
            spans = [
                span(text, x0=x, y0=y - 8, y1=y + 2, baseline=y, seq=int(y * 10 + x))
                for x, text in cells
            ]
            return B.Row(spans), 1

        table = B.build_parts(
            [
                row(10, (0, "1"), (20, "Fan assembly"), (200, "11J8133")),
                row(20, (0, "2"), (20, "Hinge 74H0617 74H0617"), (200, "74H0617")),
                row(30, (20, "Cable (part of P/N 11J8133)")),
                row(40, (0, "3"), (20, "Bangladesh, Pakistan,"), (200, "14F0015")),
                row(50, (20, "South Africa")),
                row(60, (0, "1"), (20, "The fan is supplied with the system board.")),
            ]
        )
        rows = [(r.kind, r.index, B.plain(r.runs), r.frus) for r in table.rows]
        self.assertEqual(
            rows,
            [
                ("item", "1", "Fan assembly", ["11J8133"]),
                ("item", "2", "Hinge", ["74H0617"] * 3),
                ("item", "", "Cable (part of P/N 11J8133)", []),
                ("item", "3", "Bangladesh, Pakistan, South Africa", ["14F0015"]),
                ("note", "", "1 The fan is supplied with the system board.", []),
            ],
        )


class ManualTests(unittest.TestCase):
    def test_bookmarks_match_their_headings(self) -> None:
        self.assertTrue(_matches("System (Rear View)", "Rear View"))
        self.assertTrue(
            _matches(
                "Safety Notices (Multi-lingual Translations)",
                "Safety Notices (Multi-lingual",
            )
        )
        self.assertFalse(_matches("1050 Standby Battery", "1040 IC DRAM Card"))

    def test_shared_chapters_drop_only_whole_model_sections(self) -> None:
        part = Part("tpvol2.pdf", "test", models=("355",))
        self.assertFalse(_wanted("Removals Models 370C, 750x, 755C, 755Cs", part, 2))
        self.assertTrue(
            _wanted(
                "System - Front View (750, 750Cx, 755Cx, 370C, 360x, 355x)", part, 2
            )
        )
        self.assertTrue(
            _wanted("1085 Bezel (360x)", part, 3)
        )  # shares its steps with 1080
        self.assertFalse(_wanted("Laser Compliance Statement", part, 1))


class OutputTests(unittest.TestCase):
    def test_fru_lookup_names_the_list_behind_a_language_or_country(self) -> None:
        def listing(title: str, *rows: B.PartRow) -> Section:
            return Section(title, 1, 1, blocks=[B.PartsTable(list(rows), page=1)])

        def item(text: str, number: str, index: str = "") -> B.PartRow:
            return B.PartRow("item", [B.Run(text)], index=index, frus=[number], level=0)

        part = ManualPart(
            None,
            None,
            1,
            1,
            [
                listing("Keyboard", item("U.S. English", "11J8133")),
                listing("Parts Listing", item("Hinge", "74H0617", "1")),
            ],
        )
        self.assertEqual(
            [r["description"] for r in fru_rows("2620", [part])],
            ["Keyboard – U.S. English", "Hinge"],
        )

    def test_error_code_notation(self) -> None:
        self.assertEqual(code_patterns("191XX"), ["191XX"])
        self.assertEqual(code_patterns("0001 XX XX (not listed above)"), ["0001XXXX"])
        self.assertEqual(
            code_patterns("301, 303, 3XX (301: Keyboard error.)"), ["301", "303", "3XX"]
        )
        self.assertEqual(code_patterns("201–203"), ["201..203"])
        self.assertEqual(code_patterns("163 (Time and Date was not set.)"), ["163"])
        self.assertEqual(
            code_patterns("I9990301 I9990302 I9990305"),
            ["I9990301", "I9990302", "I9990305"],
        )
        self.assertEqual(
            code_patterns("200352 or 200353 - PMI Error"), ["200352", "200353"]
        )
        self.assertEqual(
            code_patterns("200453 or 200459 - Configuration Error This message"),
            ["200453", "200459"],
        )
        self.assertEqual(
            code_patterns(
                "0210XX XA (60MB) 0210XX XI (108MB) 0210XX XU (Size unknown)"
            ),
            ["0210XXXA", "0210XXXI", "0210XXXU"],
        )

    def test_drawings_are_recoloured_for_the_dark_theme(self) -> None:
        self.assertEqual(_shade(1, 1, 1), PAPER_HEX)
        self.assertEqual(_shade(0.137, 0.122, 0.125), INK_HEX)  # IBM's black ink
        grey = int(_shade(0.5, 0.5, 0.5)[1:3], 16)
        self.assertTrue(int(PAPER_HEX[1:3], 16) < grey < int(INK_HEX[1:3], 16))

    def test_manual_overview_tables_stand_in_for_missing_specs(self) -> None:
        def cell(text: str, header: bool = False) -> B.Cell:
            return B.Cell([B.Para([B.Run(text)], 1, 0.0, 8.0, 8.0)], header=header)

        def overview(title: str, cpu: str) -> Section:
            rows = [
                [cell("Feature", True), cell("Description", True)],
                [cell("Processor (MHz)"), cell(cpu)],
                [cell("Bus Architecture"), cell("Micro Channel")],
                [cell("")],
            ]
            return Section(title, 1, 1, blocks=[B.Table(rows, 1, 1, 2)])

        part = ManualPart(
            None,
            None,
            1,
            1,
            [
                overview("Product Overview (P70)", "386 20-MHz"),
                overview("Product Overview (P75)", "486 33-MHz"),
                Section("General Checkout", 1, 1),
            ],
        )
        rows, fields = specs.overview([part], "PS/2 P70 and P75")
        self.assertEqual([r["variant"] for r in rows], ["P70", "P75"])
        html = specs.matrix(rows, fields)
        self.assertIn('<td colspan="2" class="spec-common">Micro Channel</td>', html)
        self.assertIn("<td>486 33-MHz</td>", html)

    def test_parts_and_procedure_figures_pair_beside_their_content(self) -> None:
        from types import SimpleNamespace
        from tools.partsgen import render

        class FakeArt:
            def figure(self, fig, title):
                return f"/static/images/parts/fake/{fig.region.index}.svg", 200.0, 300.0

        def fig(idx: int) -> B.Figure:
            return B.Figure(SimpleNamespace(index=idx), page=1)

        ctx = render.Context([], FakeArt())
        ctx.titles = ["Parts Listing 765D"]
        parts = B.PartsTable(
            [B.PartRow("item", [B.Run("LCD")], index="1", frus=["11J8133"], level=0)],
            page=1,
        )
        html = render.render_blocks([fig(1), parts], ctx, level=4)
        self.assertIn('class="figure-parts callout-explorer"', html)
        self.assertIn('class="explorer-art figure-parts-art"', html)
        self.assertIn('class="explorer-key figure-parts-table"', html)

        para = B.Para([B.Run("Remove latch.")], 1, 0.0, 8.0, 8.0)
        split_html = render.render_blocks([para, fig(2), fig(3)], ctx, level=4)
        self.assertIn('<div class="figure-split">', split_html)
        self.assertIn('<div class="figure-row">', split_html)

        # Bridging caption between diagram and parts table still pairs them 50/50.
        caption = B.Para([B.Run("System Unit")], 1, 0.0, 8.0, 8.0)
        bridged = render.render_blocks([fig(1), caption, parts], ctx, level=4)
        self.assertIn('class="figure-parts callout-explorer"', bridged)
        self.assertIn("System Unit", bridged)

    def test_stacked_safety_notice_boxes_stay_boxes_with_complete_sentences(
        self,
    ) -> None:
        doc = document("vol4hmm.pdf")
        layout = analyse(doc.page(466))
        boxes = [i for i in layout.items if getattr(i, "kind", None) == "box"]
        figures = [i for i in layout.items if getattr(i, "kind", None) == "figure"]
        self.assertEqual(len(boxes), 4)
        self.assertEqual(figures, [])
        joined = " ".join(s.text for b in boxes for s in b.spans)
        self.assertIn("disconnect any interconnecting cables.", joined)

    def test_floating_callout_satellites_merge_into_their_diagram(self) -> None:
        # ThinkPad 701C Top System Board (tpvol2 p.194) places callout boxes 10-18 pt
        # outside the board outline; all 8 callouts must stay in one single figure.
        lay = analyse(document("tpvol2.pdf").page(194))
        figures = [i for i in lay.items if getattr(i, "kind", None) == "figure"]
        self.assertEqual(len(figures), 1)
        labels = {s.text.strip() for s in figures[0].spans if s.text.strip()}
        self.assertEqual(labels, {str(n) for n in range(1, 9)})

    def test_hanging_indent_paragraphs_continue_across_wrapped_lines(self) -> None:
        builder = B.Builder(8.0)
        builder.feed(
            B.Row(
                [
                    span("SIMUL", x0=21.0, baseline=10.0),
                    span("Allows you to enable", x0=78.0, baseline=10.0),
                ]
            ),
            1,
        )
        builder.feed(B.Row([span("simultaneous display.", x0=78.0, baseline=20.0)]), 1)
        self.assertEqual(len(builder.blocks), 1)
        self.assertEqual(
            builder.blocks[0].text, "SIMUL Allows you to enable simultaneous display."
        )

    def test_svg_render_omits_fixed_pixel_bounds_for_crisp_zoom(self) -> None:
        import fitz
        from tools.partsgen import svg

        markup = svg.render(
            fitz.Rect(0, 0, 180, 420),
            [],
            [span("24", x0=10, baseline=20)],
            title="Test",
        )
        self.assertIn('viewBox="0 0 184 424"', markup)
        self.assertIn('preserveAspectRatio="xMidYMid meet"', markup)
        self.assertNotIn('width="184"', markup)
        self.assertNotIn('height="424"', markup)

    def test_flow_parser_builds_decision_tree_with_nested_branches_and_art(
        self,
    ) -> None:
        from tools.partsgen import flow

        doc = document("tpvol1.pdf")
        # 2614 General Checkout spans pp. 60-64 with depth 0, 1, 2 branches.
        blocks = []
        in_flow = False
        for pno in range(60, 65):
            lay = analyse(doc.page(pno), in_flow)
            in_flow = lay.ends_in_flow
            for item in lay.items:
                if getattr(item, "kind", None) == "flow":
                    blocks.append(B.Flow(item, pno))
        steps = flow.parse_flow(blocks)
        self.assertIsNotNone(steps)
        by_num = {s.num: s for s in steps}
        self.assertEqual(len(steps), 39)
        self.assertEqual(
            (by_num["001"].yes_step, by_num["001"].no_step), ("003", "002")
        )
        self.assertTrue(by_num["002"].pure_redirect)
        self.assertEqual(by_num["002"].goto_step, "010")
        # Depth-2 nested branch: 012 -> No:013 (Yes:015, No:014), Yes:016
        self.assertEqual(
            (by_num["012"].yes_step, by_num["012"].no_step), ("016", "013")
        )
        self.assertEqual(
            (by_num["013"].yes_step, by_num["013"].no_step), ("015", "014")
        )
        self.assertEqual(by_num["014"].depth, 2)

        # 3546 External Keyboard (p. 416) includes an embedded pinout diagram inside Step 001.
        lay416 = analyse(doc.page(416), False)
        f416 = [
            B.Flow(item, 416)
            for item in lay416.items
            if getattr(item, "kind", None) == "flow"
        ]
        kb_steps = flow.parse_flow(f416)
        self.assertIsNotNone(kb_steps)
        self.assertEqual([s.num for s in kb_steps], ["001", "002", "003"])
        self.assertEqual(len(kb_steps[0].art), 1)

    def test_flow_text_keeps_first_letters_and_every_step_link(self) -> None:
        from tools.partsgen import flow

        # The gap after a bullet can be between spans, or a space inside one.
        for spans in (
            [span("•"), span("Replace it.", 12.0)],
            [span("• Replace it.")],
            [span("• "), span("Replace it.", 12.0)],
            [span("•"), span(" Replace", 12.0), span("it.", 60.0)],
        ):
            row = B.Row(spans)
            prefix = flow.BULLET.match(row.text).group(0)
            self.assertEqual(
                flow._strip_prefix_from_row(row, prefix).text, "Replace it."
            )

        step = flow.PURE_GOTO.match("Continue with Step 014.")
        self.assertEqual(step.group(1), "014")

    def test_generated_flows_link_every_yes_no_step(self) -> None:
        parts = Path(__file__).resolve().parents[1] / "templates" / "parts"
        # A note follows the question in this step, so it has no separate question.
        html = (parts / "2523.html").read_text(encoding="utf-8")
        step = html.split('id="flow-general-checkout-step-009"')[1].split("</li>\n<li")[
            0
        ]
        self.assertIn('data-choose="yes" data-target="011"', step)
        self.assertIn('data-choose="no" data-target="010"', step)

    def test_figures_list_only_the_callouts_drawn_as_text(self) -> None:
        import fitz
        from tools.partsgen import render

        class FakeArt:
            def figure(self, fig, title):
                return "/static/images/parts/fake/1.svg", 200.0, 300.0

        def figure(*spans) -> str:
            region = SimpleNamespace(
                index=1, rect=fitz.Rect(0, 0, 196, 296), spans=list(spans)
            )
            return render.render_blocks(
                [B.Figure(region, page=1)], render.Context([], FakeArt()), level=4
            )

        self.assertIn(
            'data-callouts="1 2 3 J4"',
            figure(span("1"), span("2 3"), span("J4"), span("Front view"), span("2")),
        )
        self.assertNotIn("data-callouts", figure(span("Front view")))

    def test_tall_figures_and_short_tables_receive_layout_modifiers(self) -> None:
        from types import SimpleNamespace
        import fitz
        from tools.partsgen import render

        class FakeArt:
            def figure(self, fig, title):
                return f"/static/images/parts/fake/{fig.region.index}.svg", 190.0, 460.0

        fig = B.Figure(SimpleNamespace(index=1, rect=fitz.Rect(0, 0, 186, 456)), page=1)
        ctx = render.Context([], FakeArt())
        ctx.titles = ["Parts Listing 765D"]
        parts = B.PartsTable(
            [B.PartRow("item", [B.Run("LCD")], index="24", frus=["11J8133"], level=0)],
            page=1,
        )
        html = render.render_blocks([fig, parts], ctx, level=4)
        self.assertIn("figure-tall", html)
        self.assertIn('data-callout="24"', html)
        self.assertIn('data-diagram-title="Parts Listing 765D"', html)
        self.assertNotIn("figure-parts-short", html)

        cell = lambda text, hdr=False: B.Cell(
            [B.Para([B.Run(text)], 1, 0.0, 8.0, 8.0)], header=hdr
        )
        short_tbl = B.Table(
            [[cell("Step", True), cell("Screw", True)], [cell("1"), cell("M2 x 4")]],
            1,
            1,
            2,
        )
        short_html = render.render_blocks([fig, short_tbl], ctx, level=4)
        self.assertIn("figure-parts-short", short_html)

        # Small technical connector pinouts (e.g. tpvol2 p083-1 at 68x74 pt) stay
        # zoomable medium figures and pair beside their voltage table, not icons.
        pinout = B.Figure(
            SimpleNamespace(index=2, rect=fitz.Rect(0, 0, 68.4, 73.7), spans=[]),
            page=83,
        )
        pin_html = render.render_blocks([pinout, short_tbl], ctx, level=4)
        self.assertIn("figure-medium", pin_html)
        self.assertNotIn("hmm-figure-compact", pin_html)
        self.assertIn("figure-parts-short", pin_html)
        self.assertIn("data-diagram-title=", pin_html)

        # Genuine tiny icons (<= 58 px) remain compact.
        icon = B.Figure(
            SimpleNamespace(index=3, rect=fitz.Rect(0, 0, 14, 14), spans=[]), page=1
        )
        icon_html = render.render_blocks([icon], ctx, level=4)
        self.assertIn("hmm-figure-compact", icon_html)
        self.assertNotIn("data-diagram-title=", icon_html)

    def test_callout_legend_continues_across_pages_and_pairs_with_multiple_exploded_views(
        self,
    ) -> None:
        from types import SimpleNamespace
        import fitz
        from tools.partsgen import render

        # Real CL57 SX (8554) FRU Removals pp. 147-149: all 50 numbered entries stay in one Legend.
        doc = document("tpvol1.pdf")
        builder = B.Builder(doc.body_size, doc=doc)
        for pno in range(147, 150):
            for item in analyse(doc.page(pno)).items:
                builder.feed(item, pno)
        legends = [b for b in builder.blocks if isinstance(b, B.Legend)]
        self.assertEqual(len(legends), 1)
        self.assertEqual(len(legends[0].entries), 50)
        self.assertEqual(
            (legends[0].entries[0].callout, legends[0].entries[-1].callout), ("1", "50")
        )

        # Multi-figure captioned exploded views pair beside the numbered legend.
        class FakeArt:
            def figure(self, fig, title):
                return f"/static/images/parts/fake/{fig.region.index}.svg", 200.0, 480.0

        f1 = B.Figure(
            SimpleNamespace(index=1, rect=fitz.Rect(0, 0, 196, 476), spans=[]), page=150
        )
        f2 = B.Figure(
            SimpleNamespace(index=2, rect=fitz.Rect(0, 0, 210, 408), spans=[]), page=151
        )
        c1 = B.Para([B.Run("Model CL57 Exploded View")], 150, 0.0, 8.0, 8.0)
        c2 = B.Para([B.Run("Model CL57 Exploded View (continued)")], 151, 0.0, 8.0, 8.0)
        ctx = render.Context([], FakeArt())
        ctx.titles = ["FRU Removals and Replacements"]
        html = render.render_blocks([legends[0], c1, f1, c2, f2], ctx, level=4)
        self.assertIn(
            "figure-legend-group callout-explorer callout-explorer-multi figure-legend-multi",
            html,
        )
        self.assertIn('data-slide-label="Model CL57 Exploded View"', html)
        self.assertIn('data-slide-label="Model CL57 Exploded View (continued)"', html)
        self.assertIn('data-callout="50"', html)

    def test_multi_figure_parts_listing_and_split_bookmark_reunion(self) -> None:
        from types import SimpleNamespace
        import fitz
        from tools.partsgen import render
        from tools.partsgen.manual import _reunite_split_figures

        class FakeArt:
            def figure(self, fig, title):
                return f"/static/images/parts/fake/{fig.region.index}.svg", 180.0, 455.0

        # ThinkPad 510Cs (2604) pattern: Figure + "Parts Listing (continued)" + Figure + PartsTable
        f1 = B.Figure(
            SimpleNamespace(index=1, rect=fitz.Rect(0, 0, 176, 451), spans=[]), page=294
        )
        cont = B.Para([B.Run("Parts Listing (continued)")], 295, 0.0, 8.0, 8.0)
        f2 = B.Figure(
            SimpleNamespace(index=2, rect=fitz.Rect(0, 0, 170, 449), spans=[]), page=295
        )
        lead = B.Para([B.Run("ThinkPad 510 System Unit FRUs")], 296, 0.0, 8.0, 8.0)
        parts = B.PartsTable(
            [
                B.PartRow(
                    "item", [B.Run("Keyboard")], index="1", frus=["84G1111"], level=0
                )
            ],
            page=296,
        )
        ctx = render.Context([], FakeArt())
        ctx.titles = ["Parts Listing"]
        html = render.render_blocks([f1, cont, f2, lead, parts], ctx, level=4)
        self.assertIn("figure-parts callout-explorer callout-explorer-multi", html)
        self.assertIn('data-slide-label="Parts Listing"', html)
        self.assertIn('data-slide-label="Parts Listing (continued)"', html)
        self.assertEqual(html.count('class="explorer-slide"'), 2)

        # Parent-child bookmark split: parent has diagram, first child has PartsTable
        parent = Section("Parts Listing", 1, 115, blocks=[f1])
        child = Section("System Unit", 2, 116, blocks=[parts])
        parent.children = [child]
        _reunite_split_figures([parent])
        self.assertEqual(parent.blocks, [])
        self.assertEqual(len(child.blocks), 2)
        self.assertIs(child.blocks[0], f1)
        self.assertIs(child.blocks[1], parts)

    def test_rowspan_table_preserves_column_alignment_and_overview_merges_into_specs(
        self,
    ) -> None:
        # vol4hmm p.449 Diagnostic Error Codes table uses rowspan on the Icon column.
        doc = document("vol4hmm.pdf")
        builder = B.Builder(doc.body_size, doc=doc)
        for item in analyse(doc.page(449)).items:
            builder.feed(item, 449)
        table = next(b for b in builder.blocks if isinstance(b, B.Table))
        # Row 1: Icon (rowspan=4), "001", "System board"; Row 2: "003", "Keyboard"
        self.assertEqual(table.rows[1][0].rowspan, 4)
        self.assertEqual(table.rows[1][1].blocks[0].text, "001")
        self.assertEqual(table.rows[2][0].blocks[0].text, "003")

        # Product Overview spec enrichment fills blank golden cells and prunes pure-spec overviews.
        cell = lambda text, hdr=False: B.Cell(
            [B.Para([B.Run(text)], 1, 0.0, 8.0, 8.0)], header=hdr
        )
        ov_table = B.Table(
            [
                [cell("Feature", True), cell("Description", True)],
                [cell("Bus architecture"), cell("PCI bus")],
                [cell("CMOS RAM"), cell("114 bytes + 4 kilobytes")],
                [cell("Infrared transfer"), cell("IrDA 1.0")],
            ],
            1,
            1,
            2,
        )
        ov_sec = Section("Product Overview (765D, 765L)", 1, 1, blocks=[ov_table])
        keep_sec = Section("General Checkout", 1, 2, blocks=[])
        part = ManualPart(
            Part("vol4hmm.pdf", "ThinkPad 765D and 765L"),
            None,
            1,
            2,
            [ov_sec, keep_sec],
        )
        rows = [{"variant": "ThinkPad 765D", "bus_architecture": "", "cmos_ram": ""}]
        enriched = specs.enrich(rows, [part])
        self.assertEqual(enriched[0]["bus_architecture"], "PCI bus")
        self.assertEqual(enriched[0]["cmos_ram"], "114 bytes + 4 KB")
        self.assertEqual(enriched[0]["infrared"], "IrDA 1.0")
        specs.prune_overviews([part])
        self.assertEqual([s.title for s in part.sections], ["General Checkout"])

        # Printed chapter table-of-contents dot-leader lines are dropped cleanly.
        builder2 = B.Builder(8.0)
        builder2.feed(
            B.Row([span("This chapter covers ThinkPad 770.", baseline=10.0)]), 1
        )
        builder2.feed(
            B.Row(
                [
                    span(
                        "Model-Unique Functions . . . . . . . . . . . . 49",
                        baseline=20.0,
                    )
                ]
            ),
            1,
        )
        self.assertEqual(len(builder2.blocks), 1)
        self.assertEqual(builder2.blocks[0].text, "This chapter covers ThinkPad 770.")


class AtomicPublicationTests(unittest.TestCase):
    def _fixture(self, root: Path):
        parts_dir = root / "templates" / "parts"
        art_dir = root / "static" / "images" / "parts"
        data_dir = root / "data"
        parts_dir.mkdir(parents=True)
        (art_dir / "oldbook").mkdir(parents=True)
        data_dir.mkdir(parents=True)

        (parts_dir / "2630.html").write_text("OLD-2630", encoding="utf-8")
        (parts_dir / "2610.html").write_text("OLD-2610", encoding="utf-8")
        (parts_dir / "stale.html").write_text("STALE", encoding="utf-8")
        (art_dir / "oldbook" / "p001-1.svg").write_text(
            "<svg>OLD</svg>", encoding="utf-8"
        )
        (data_dir / "fru_index.csv").write_text("OLD-FRU\n", encoding="utf-8")
        (data_dir / "post_codes.csv").write_text("OLD-POST\n", encoding="utf-8")
        (data_dir / "library_documents.json").write_text(
            '{"documents": []}', encoding="utf-8"
        )

        catalogue = {
            "2630": SimpleNamespace(
                mt="2630", name="ThinkPad 701", family="laptops", types=()
            ),
            "2610": SimpleNamespace(
                mt="2610", name="ThinkPad 340", family="laptops", types=()
            ),
        }
        families = {"laptops": "ThinkPad Laptops"}
        sources_map = {
            "2630": SimpleNamespace(parts=[]),
            "2610": SimpleNamespace(parts=[]),
        }
        return parts_dir, art_dir, data_dir, catalogue, families, sources_map

    def test_full_build_stages_and_swaps_atomically_on_success(self) -> None:
        from tools.partsgen import __main__ as partsgen_main
        from tools.partsgen.render import write_text_atomic

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parts_dir, art_dir, data_dir, catalogue, families, sources_map = (
                self._fixture(root)
            )

            def fake_page(machine, family, model, rows, sources, parts, library, art):
                key = f"newbook/{machine.mt}.svg"
                write_text_atomic(art.out_dir / key, f"<svg>{machine.mt}</svg>")
                art.written[key] = (100.0, 100.0)
                return f"NEW-{machine.mt}"

            def fake_fru(mt, _parts):
                return [
                    dict(
                        number=f"00A{mt}",
                        machine=mt,
                        section="parts",
                        heading="Parts",
                        description="Board",
                    )
                ]

            def fake_post(mt, _parts):
                return [
                    dict(
                        pattern="161",
                        mt=mt,
                        section="err",
                        kind="POST",
                        scope="",
                        entry="161",
                        pdf="",
                        page="",
                    )
                ]

            with (
                mock.patch.object(partsgen_main, "page", side_effect=fake_page),
                mock.patch.object(partsgen_main.specs, "load", return_value=[]),
                mock.patch.object(
                    partsgen_main.lookups, "fru_rows", side_effect=fake_fru
                ),
                mock.patch.object(
                    partsgen_main.lookups, "post_rows", side_effect=fake_post
                ),
            ):
                partsgen_main.build(
                    ["2630", "2610"],
                    full=True,
                    catalogue=catalogue,
                    families=families,
                    library=[],
                    load_model_spec=lambda _mt: None,
                    sources_map=sources_map,
                    parts_dir=parts_dir,
                    art_dir=art_dir,
                    data_dir=data_dir,
                )

            self.assertEqual(
                (parts_dir / "2630.html").read_text(encoding="utf-8"), "NEW-2630"
            )
            self.assertEqual(
                (parts_dir / "2610.html").read_text(encoding="utf-8"), "NEW-2610"
            )
            self.assertFalse((parts_dir / "stale.html").exists())
            self.assertEqual(
                (art_dir / "newbook" / "2630.svg").read_text(encoding="utf-8"),
                "<svg>2630</svg>",
            )
            self.assertFalse((art_dir / "oldbook" / "p001-1.svg").exists())
            self.assertIn(
                "00A2630", (data_dir / "fru_index.csv").read_text(encoding="utf-8")
            )
            self.assertIn(
                "161,2610", (data_dir / "post_codes.csv").read_text(encoding="utf-8")
            )
            self.assertEqual(
                (data_dir / "library_documents.json").read_text(encoding="utf-8"),
                '{"documents": []}',
            )
            self.assertEqual(list(root.glob(".partsgen-stage-*")), [])

    def test_full_build_mid_run_failure_leaves_existing_outputs_untouched(self) -> None:
        from tools.partsgen import __main__ as partsgen_main
        from tools.partsgen.render import write_text_atomic

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parts_dir, art_dir, data_dir, catalogue, families, sources_map = (
                self._fixture(root)
            )

            def failing_page(
                machine, family, model, rows, sources, parts, library, art
            ):
                key = f"newbook/{machine.mt}.svg"
                write_text_atomic(art.out_dir / key, f"<svg>{machine.mt}</svg>")
                art.written[key] = (100.0, 100.0)
                if machine.mt == "2610":
                    raise RuntimeError("boom on second machine")
                return f"NEW-{machine.mt}"

            with (
                mock.patch.object(partsgen_main, "page", side_effect=failing_page),
                mock.patch.object(partsgen_main.specs, "load", return_value=[]),
                mock.patch.object(partsgen_main.lookups, "fru_rows", return_value=[]),
                mock.patch.object(partsgen_main.lookups, "post_rows", return_value=[]),
            ):
                with self.assertRaisesRegex(RuntimeError, "boom on second machine"):
                    partsgen_main.build(
                        ["2630", "2610"],
                        full=True,
                        catalogue=catalogue,
                        families=families,
                        library=[],
                        load_model_spec=lambda _mt: None,
                        sources_map=sources_map,
                        parts_dir=parts_dir,
                        art_dir=art_dir,
                        data_dir=data_dir,
                    )

            # Every pre-existing output must remain completely untouched, and staging cleaned up.
            self.assertEqual(
                (parts_dir / "2630.html").read_text(encoding="utf-8"), "OLD-2630"
            )
            self.assertEqual(
                (parts_dir / "2610.html").read_text(encoding="utf-8"), "OLD-2610"
            )
            self.assertEqual(
                (parts_dir / "stale.html").read_text(encoding="utf-8"), "STALE"
            )
            self.assertEqual(
                (art_dir / "oldbook" / "p001-1.svg").read_text(encoding="utf-8"),
                "<svg>OLD</svg>",
            )
            self.assertFalse((art_dir / "newbook").exists())
            self.assertEqual(
                (data_dir / "fru_index.csv").read_text(encoding="utf-8"), "OLD-FRU\n"
            )
            self.assertEqual(
                (data_dir / "post_codes.csv").read_text(encoding="utf-8"), "OLD-POST\n"
            )
            self.assertEqual(list(root.glob(".partsgen-stage-*")), [])

    def test_full_build_mid_publish_failure_rolls_back_all_targets(self) -> None:
        from tools.partsgen import __main__ as partsgen_main
        from tools.partsgen.render import write_text_atomic

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parts_dir, art_dir, data_dir, catalogue, families, sources_map = (
                self._fixture(root)
            )

            def fake_page(machine, family, model, rows, sources, parts, library, art):
                key = f"newbook/{machine.mt}.svg"
                write_text_atomic(art.out_dir / key, f"<svg>{machine.mt}</svg>")
                art.written[key] = (100.0, 100.0)
                return f"NEW-{machine.mt}"

            real_replace = os.replace
            post_target = data_dir / "post_codes.csv"

            def fail_on_post_publish(src, dst):
                if Path(dst) == post_target and Path(src).parent.name == "data":
                    raise OSError("simulated publish failure")
                return real_replace(src, dst)

            with (
                mock.patch.object(partsgen_main, "page", side_effect=fake_page),
                mock.patch.object(partsgen_main.specs, "load", return_value=[]),
                mock.patch.object(partsgen_main.lookups, "fru_rows", return_value=[]),
                mock.patch.object(partsgen_main.lookups, "post_rows", return_value=[]),
                mock.patch.object(
                    partsgen_main.os, "replace", side_effect=fail_on_post_publish
                ),
            ):
                with self.assertRaisesRegex(OSError, "simulated publish failure"):
                    partsgen_main.build(
                        ["2630", "2610"],
                        full=True,
                        catalogue=catalogue,
                        families=families,
                        library=[],
                        load_model_spec=lambda _mt: None,
                        sources_map=sources_map,
                        parts_dir=parts_dir,
                        art_dir=art_dir,
                        data_dir=data_dir,
                    )

            self.assertEqual(
                (parts_dir / "2630.html").read_text(encoding="utf-8"), "OLD-2630"
            )
            self.assertEqual(
                (parts_dir / "2610.html").read_text(encoding="utf-8"), "OLD-2610"
            )
            self.assertEqual(
                (art_dir / "oldbook" / "p001-1.svg").read_text(encoding="utf-8"),
                "<svg>OLD</svg>",
            )
            self.assertFalse((art_dir / "newbook").exists())
            self.assertEqual(
                (data_dir / "fru_index.csv").read_text(encoding="utf-8"), "OLD-FRU\n"
            )
            self.assertEqual(
                (data_dir / "post_codes.csv").read_text(encoding="utf-8"), "OLD-POST\n"
            )
            self.assertEqual(list(root.glob(".partsgen-stage-*")), [])

    def test_partial_build_replaces_only_target_files_and_rolls_back_on_failure(
        self,
    ) -> None:
        from tools.partsgen import __main__ as partsgen_main
        from tools.partsgen.render import write_text_atomic

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parts_dir, art_dir, data_dir, catalogue, families, sources_map = (
                self._fixture(root)
            )

            def fake_page(machine, family, model, rows, sources, parts, library, art):
                key = f"newbook/{machine.mt}.svg"
                write_text_atomic(art.out_dir / key, f"<svg>{machine.mt}</svg>")
                art.written[key] = (100.0, 100.0)
                return f"NEW-{machine.mt}"

            with (
                mock.patch.object(partsgen_main, "page", side_effect=fake_page),
                mock.patch.object(partsgen_main.specs, "load", return_value=[]),
                mock.patch.object(partsgen_main.lookups, "fru_rows", return_value=[]),
                mock.patch.object(partsgen_main.lookups, "post_rows", return_value=[]),
            ):
                partsgen_main.build(
                    ["2630"],
                    full=False,
                    catalogue=catalogue,
                    families=families,
                    library=[],
                    load_model_spec=lambda _mt: None,
                    sources_map=sources_map,
                    parts_dir=parts_dir,
                    art_dir=art_dir,
                    data_dir=data_dir,
                )

            self.assertEqual(
                (parts_dir / "2630.html").read_text(encoding="utf-8"), "NEW-2630"
            )
            self.assertEqual(
                (parts_dir / "2610.html").read_text(encoding="utf-8"), "OLD-2610"
            )
            self.assertEqual(
                (art_dir / "oldbook" / "p001-1.svg").read_text(encoding="utf-8"),
                "<svg>OLD</svg>",
            )
            self.assertEqual(
                (art_dir / "newbook" / "2630.svg").read_text(encoding="utf-8"),
                "<svg>2630</svg>",
            )
            self.assertEqual(
                (data_dir / "fru_index.csv").read_text(encoding="utf-8"), "OLD-FRU\n"
            )
            self.assertEqual(
                (data_dir / "post_codes.csv").read_text(encoding="utf-8"), "OLD-POST\n"
            )
            self.assertEqual(list(root.glob(".partsgen-stage-*")), [])

            # Partial build failure on second machine must leave 2630 untouched too.
            def failing_partial(
                machine, family, model, rows, sources, parts, library, art
            ):
                if machine.mt == "2610":
                    raise RuntimeError("partial fail")
                return "BROKEN-2630"

            with (
                mock.patch.object(partsgen_main, "page", side_effect=failing_partial),
                mock.patch.object(partsgen_main.specs, "load", return_value=[]),
                mock.patch.object(partsgen_main.lookups, "fru_rows", return_value=[]),
                mock.patch.object(partsgen_main.lookups, "post_rows", return_value=[]),
            ):
                with self.assertRaisesRegex(RuntimeError, "partial fail"):
                    partsgen_main.build(
                        ["2630", "2610"],
                        full=False,
                        catalogue=catalogue,
                        families=families,
                        library=[],
                        load_model_spec=lambda _mt: None,
                        sources_map=sources_map,
                        parts_dir=parts_dir,
                        art_dir=art_dir,
                        data_dir=data_dir,
                    )

            self.assertEqual(
                (parts_dir / "2630.html").read_text(encoding="utf-8"), "NEW-2630"
            )
            self.assertEqual(
                (parts_dir / "2610.html").read_text(encoding="utf-8"), "OLD-2610"
            )
            self.assertEqual(list(root.glob(".partsgen-stage-*")), [])

    def test_write_text_atomic_preserves_existing_file_on_error(self) -> None:
        from tools.partsgen import render
        from tools.partsgen.render import write_text_atomic

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "sample.svg"
            target.write_text("ORIGINAL", encoding="utf-8")
            with mock.patch.object(
                render.os, "replace", side_effect=OSError("replace failed")
            ):
                with self.assertRaisesRegex(OSError, "replace failed"):
                    write_text_atomic(target, "CORRUPT")
            self.assertEqual(target.read_text(encoding="utf-8"), "ORIGINAL")
            self.assertEqual(list(Path(tmp).glob("*.tmp")), [])

    def test_fru_link_sets_nofollow_and_page_metadata_is_concise(self) -> None:
        import json
        from tools.partsgen import page as partsgen_page
        from tools.partsgen import render
        from web.main import MACHINES

        self.assertEqual(
            render.fru_link("95F4878"),
            '<a class="fru" href="/fru?q=95F4878" rel="nofollow">95F4878</a>',
        )
        for machine in MACHINES:
            desc = partsgen_page.describe(machine, parts=[object()])
            self.assertGreater(len(desc), 40)
            self.assertLessEqual(len(desc), 160)
        ld = partsgen_page.structured_data(MACHINES[0], [], [], None)
        payload = json.loads(
            ld.removeprefix('<script type="application/ld+json">').removesuffix(
                "</script>"
            )
        )
        article = next(n for n in payload["@graph"] if n["@type"] == "TechArticle")
        self.assertIn("dateModified", article)


if __name__ == "__main__":
    unittest.main()
