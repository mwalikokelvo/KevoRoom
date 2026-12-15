import unittest
from kevoroom.optimizer import review, apply_safe, classify

TEXT = """# Bot instructions
model: old-model
model: old-model
price: $5 per month
guideline: be brief
valid until 2020-01-01
"""

class OptimizerTest(unittest.TestCase):
    def setUp(self):
        self.props = review("bot.md", TEXT,
                            canonical={"model": "new-model", "price": "$9 per month"},
                            today="2026-12-15")

    def test_detects_stale_duplicate_expired(self):
        reasons = " ".join(p["reason"] for p in self.props)
        self.assertIn("stale model", reasons)
        self.assertIn("duplicate", reasons)
        self.assertIn("expired", reasons)
        self.assertTrue(all(p["diff"] for p in self.props))

    def test_pricing_held_safe_applied(self):
        out, audit = apply_safe(TEXT, self.props)
        self.assertIn("model: new-model", out)
        self.assertIn("price: $5 per month", out)  # approval class untouched
        self.assertNotIn("2020-01-01", out)
        actions = {a["action"] for a in audit}
        self.assertIn("auto_corrected", actions)
        self.assertIn("held_for_approval", actions)

    def test_classify(self):
        self.assertEqual(classify("release on tap", "release now"), "approval")
        self.assertEqual(classify("be brief", "be concise"), "safe")

if __name__ == "__main__":
    unittest.main()
