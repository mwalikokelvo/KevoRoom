import unittest

from kevoroom.ship_check import ITEMS, applicable, evaluate, report_md


class ShipCheckTest(unittest.TestCase):
    def test_22_items_unique(self):
        self.assertEqual(len(ITEMS), 22)
        self.assertEqual(len({i[0] for i in ITEMS}), 22)

    def test_missing_evidence_is_unverified_not_pass(self):
        rows, verdict = evaluate("local", {})
        self.assertEqual(verdict, "unverified")
        self.assertTrue(any(r[2] == "unverified" for r in rows))

    def test_fail_blocks(self):
        ev = {i[0]: ("pass", "evidence") for i in applicable("web")}
        ev["S10"] = ("fail", "wildcard origin")
        _, verdict = evaluate("web", ev)
        self.assertEqual(verdict, "blocked")

    def test_all_pass_ready_and_na_needs_note(self):
        ev = {i[0]: ("pass", "evidence") for i in applicable("local")}
        _, verdict = evaluate("local", ev)
        self.assertEqual(verdict, "ready")
        with self.assertRaises(ValueError):
            evaluate("local", {"S01": ("pass", "  ")})

    def test_report_names_gaps(self):
        md = report_md("web", {"S01": ("fail", "key in bundle")}, "demo")
        self.assertIn("BLOCKED", md)
        self.assertIn("S01", md)
        self.assertIn("not a promise", md)


if __name__ == "__main__":
    unittest.main()
