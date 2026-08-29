import csv
from pathlib import Path
import unittest

from bs4 import BeautifulSoup

from tools.partsgen.lookups import code_patterns
from web.main import app
from web.post_codes import match_rank, normalize


class NumericErrorTests(unittest.TestCase):
    def test_source_notation_and_non_code_numbers(self):
        self.assertEqual(code_patterns("00010200, 00010300, 00010400, 00010700"),
                         ["00010200", "00010300", "00010400", "00010700"])
        self.assertEqual(code_patterns("000655XX, 000662XX 000670XX - 000675XX"),
                         ["000655XX", "000662XX", "000670XX..000675XX"])
        self.assertEqual(code_patterns("1XX (not listed above)"), ["1XX"])
        self.assertEqual(code_patterns("Other codes not listed above"), [])
        self.assertEqual(code_patterns("0050…"), [])
        self.assertEqual(code_patterns("DISK ERROR: controller 8042"), [])

    def test_match_width_range_and_test_identifiers(self):
        self.assertEqual(normalize(" i9990303 "), "I9990303")
        self.assertEqual(normalize("000 161 00"), "00016100")
        self.assertEqual(match_rank("0211", "0211"), 0)
        self.assertEqual(match_rank("211", "0211"), -1)
        self.assertGreater(match_rank("00067423", "000670XX..000675XX"), 0)
        self.assertEqual(match_rank("00067600", "000670XX..000675XX"), -1)
        self.assertEqual(match_rank("1-34", "1-34"), 0)
        self.assertEqual(match_rank("134", "1-34"), -1)

    def test_generated_entries_drill_down_to_their_own_machine(self):
        index = Path(app.root_path) / "data" / "post_codes.csv"
        with index.open(encoding="utf-8", newline="") as f:
            entries = list(csv.DictReader(f))
        client = app.test_client()
        for mt in sorted({r["mt"] for r in entries}):
            page = BeautifulSoup(client.get("/parts/" + mt).data, "html.parser")
            for anchor in {r["section"] for r in entries if r["mt"] == mt}:
                self.assertIsNotNone(page.find(id=anchor), (mt, anchor))
        for r in entries:
            if r["pdf"]:
                self.assertTrue((Path(app.static_folder) / "pdf" / r["pdf"]).is_file())

    def test_cross_model_results_and_explicit_coverage_gaps(self):
        client = app.test_client()
        def search(q, mt=""):
            response = client.get("/error-codes", query_string={"q": q, "mt": mt})
            self.assertEqual(response.status_code, 200)
            return BeautifulSoup(response.data, "html.parser")
        result = search("161")
        self.assertIsNotNone(result.select_one('a[href="/parts/2635#numeric-error-codes"]'))
        self.assertIsNotNone(result.select_one('a[href="/parts/8543#symptom-to-fru-index"]'))
        self.assertIsNotNone(result.select_one('a[href="/parts/2640#560x-numeric-error-codes"]'))
        targeted = search("000 161 00", "8551")
        self.assertEqual({t.get_text(strip=True) for t in targeted.select(".doc-section code")}, {"00016100"})
        self.assertFalse(search("123456789012345").select(".doc-section"))
        self.assertFalse(search("161", "2609").select(".doc-section"))
        self.assertIn("without a numeric table", search("161", "2609").get_text())
