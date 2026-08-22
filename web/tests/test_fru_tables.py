"""Tests for the FRU/action list converter. Run from the repository root with unittest."""

import unittest

from tools.reconcile_parts.fru_tables import split_items, transform


def page(body: str) -> str:
    return "{% block title %}Test{% endblock %}\n{% raw %}\n" + body + "\n{% endraw %}\n"


TABLE = """<div class="table-scroll">
<table class="data-table">
  <thead>
    <tr>
      <th scope="col">
        <strong>FRU Code</strong>
      </th>
      <th scope="col">FRU/Action</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td>10</td>
      <td>1. Diskette Drive</td>
    </tr>
    <tr>
      <td></td>
      <td>2. Bottom System Board</td>
    </tr>
    <tr class="sub-item">
      <td>12</td>
      <td>1. <strong>Go to</strong> <a href="#memory-checkout">'Memory Checkout'</a>
        <br />
        2. System Board</td>
    </tr>
  </tbody>
</table>
</div>"""


class SplitItemsTests(unittest.TestCase):
    def test_numbered_lines_become_items(self) -> None:
        items, _ = split_items("1. <strong>Reseat</strong> <br /> 2. Keyboard <br /> 3. System Board")
        self.assertEqual(items, ["<strong>Reseat</strong>", "Keyboard", "System Board"])

    def test_wrapped_lines_join_the_item_above_and_bold_runs_merge(self) -> None:
        items, _ = split_items("1. <strong>Retry the operation after</strong> <br /> <strong>it finishes.</strong>")
        self.assertEqual(items, ["<strong>Retry the operation after it finishes.</strong>"])

    def test_inline_next_number_after_a_sentence_starts_an_item(self) -> None:
        items, _ = split_items("1. <strong>Reseat the boot device.</strong> 2. Check the sequence. <br /> 3. Reinstall")
        self.assertEqual(items, ["<strong>Reseat the boot device.</strong>", "Check the sequence.", "Reinstall"])

    def test_unsettled_cells_are_refused(self) -> None:
        for body in ("Do this: 1. A <br /> 2. B",
                     "1. A <br /> 3. B",
                     "1. A <br /> \u2022 If the speakers work",
                     "1. A <br /> <strong>NOTE:</strong> careful",
                     "1. A <ul><li>B</li></ul>"):
            with self.subTest(body=body):
                items, reason = split_items(body)
                self.assertIsNone(items)
                self.assertTrue(reason)


class TransformTests(unittest.TestCase):
    def test_table_is_rewritten_with_lists_and_merged_rows(self) -> None:
        output, report = transform(page(TABLE))
        self.assertEqual((report.converted_multi, report.rows_merged, report.th_unwrapped,
                          report.links_unquoted), (2, 1, 1, 1))
        self.assertIn('<th scope="col">FRU Code</th>', output)
        self.assertIn("<li>Diskette Drive</li>\n", output)
        self.assertIn("<li>Bottom System Board</li>\n", output)
        self.assertEqual(output.count("<tr"), 3)
        self.assertIn('<tr class="sub-item">', output)
        self.assertIn('<a href="#memory-checkout">Memory Checkout</a>', output)
        self.assertNotIn("<br />", output)

    def test_single_numbered_action_keeps_its_list(self) -> None:
        output, report = transform(page("<table><tbody><tr><td>X</td><td>1. System Board</td></tr></tbody></table>"))
        self.assertEqual(report.converted_single, 1)
        self.assertIn("<li>System Board</li>", output)

    def test_overview_and_preformatted_text_are_untouched(self) -> None:
        body = ('<article class="doc-section" id="product-overview"><table><tbody><tr><td>a</td>'
                "<td>1. A <br /> 2. B</td></tr></tbody></table></article>\n"
                "<pre>1. A <br /> 2. B <a href=\"#x\">'X'</a></pre>")
        output, report = transform(page(body))
        self.assertEqual(output, page(body))
        self.assertEqual(report.changed(), 0)

    def test_bold_labels_regain_their_space(self) -> None:
        output, _ = transform(page("<p><strong>NOTE:</strong>Do not replace a nondefective FRU.</p>"))
        self.assertIn("<strong>NOTE:</strong> Do not", output)

    def test_transform_is_idempotent(self) -> None:
        once, _ = transform(page(TABLE))
        twice, report = transform(once)
        self.assertEqual(twice, once)
        self.assertEqual(report.changed(), 0)


if __name__ == "__main__":
    unittest.main()
