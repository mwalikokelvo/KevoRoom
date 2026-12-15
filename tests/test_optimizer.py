import unittest
from kevoroom.optimizer import review, apply_safe, classify

TEXT = """# Bot instructions
model: old-model
model: old-model
price: $5 per month
cost: 5
guideline: never share private notes
valid until 2020-01-01
"""
CANON = {"model": "new-model", "price": "$9 per month", "cost": "9",
         "guideline": "share private notes"}

class OptimizerTest(unittest.TestCase):
    def setUp(self):
        self.props = review("bot.md", TEXT, canonical=CANON,
                            safe_keys=["model"], today="2026-12-15")

    def test_detects_stale_duplicate_expired(self):
        reasons = " ".join(p["reason"] for p in self.props)
        for s in ("stale model", "duplicate", "expired"):
            self.assertIn(s, reasons)
        stale = [p for p in self.props if p["reason"].startswith("stale model")][0]
        self.assertIn("-model: old-model", stale["diff"])
        self.assertIn("+model: new-model", stale["diff"])

    def test_only_allowlisted_safe_applied(self):
        out, audit = apply_safe(TEXT, self.props)
        self.assertIn("model: new-model", out)
        self.assertIn("price: $5 per month", out)
        self.assertIn("cost: 5", out)  # synonym cannot bypass
        self.assertIn("guideline: never share private notes", out)
        self.assertNotIn("2020-01-01", out)
        self.assertEqual(len(audit), len(self.props))

    def test_forged_safe_label_held(self):
        forged = [{"file": "x", "line": 4, "old": "price: $5 per month",
                   "new": "price: $99", "kind": "canonical",
                   "class": "safe", "reason": "x", "diff": ""},
                  {"file": "x", "line": 0, "old": "valid until 2020-01-01",
                   "new": "", "kind": "expired", "class": "safe",
                   "reason": "x", "diff": ""}]
        out, audit = apply_safe(TEXT, forged)
        self.assertIn("price: $5 per month", out)
        self.assertIn("valid until 2020-01-01", out)
        self.assertEqual({a["action"] for a in audit},
                         {"held_for_approval", "skipped_changed"})

    def test_classify_allowlist(self):
        self.assertEqual(classify("duplicate"), "safe")
        for kind in ("canonical", "delete", "anything"):
            self.assertEqual(classify(kind), "approval")

if __name__ == "__main__":
    unittest.main()
