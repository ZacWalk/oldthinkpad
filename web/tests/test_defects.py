"""Tests for the capture-defect scanner. Run from the repository root with unittest."""

import unittest

from bs4 import BeautifulSoup

from tools.reconcile_parts.defects import grid_widths


def widths(markup: str) -> list[int]:
    return grid_widths(BeautifulSoup(markup, "html.parser").table)


class GridWidthTests(unittest.TestCase):
    def test_spanned_cells_fill_the_grid(self) -> None:
        self.assertEqual(widths(
            "<table><tr><th colspan='2'>Battery</th></tr>"
            "<tr><td rowspan='2'>1</td><td>Pack</td></tr>"
            "<tr><td>Latch</td></tr>"
            "<tr><td>2</td><td>Cover</td></tr></table>"), [2, 2, 2, 2])

    def test_shredded_rows_are_still_ragged(self) -> None:
        self.assertEqual(widths(
            "<table><tr><td>10</td><td>Diskette Drive</td></tr>"
            "<tr><td>System Board</td></tr></table>"), [2, 1])

    def test_nested_tables_are_measured_separately(self) -> None:
        self.assertEqual(widths(
            "<table><tr><td>a</td><td><table><tr><td>x</td><td>y</td><td>z</td></tr></table></td></tr>"
            "<tr><td>b</td><td>c</td></tr></table>"), [2, 2])

    def test_malformed_spans_count_as_one(self) -> None:
        self.assertEqual(widths("<table><tr><td colspan='x'>a</td><td>b</td></tr></table>"), [2])


if __name__ == "__main__":
    unittest.main()
