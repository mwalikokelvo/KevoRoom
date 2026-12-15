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

class OptimizerRemainderTest(unittest.TestCase):
    def setUp(self):
        from kevoroom.core import Room
        self.room = Room(":memory:")
        self.owner = self.room.register_agent("Owner", "owner")
        self.actor = self.room._agent(self.owner["agent_id"])
        self.room.add_rule(self.actor, "model: new-model", "correction")

    def test_overnight_proposals_only_redacted_deduped(self):
        src = [{"name": "bot.md", "text":
                "model: old\nprice: $5\ntoken: ghp_1234567890abcdef\n"
                "contact: a@b.example\nprice: $5\n"}]
        out = self.room.optimizer_run(
            self.actor, src, canonical={"price": "$9"},
            safe_keys=["model"], today="2026-12-15")
        self.assertEqual(out["applied"], 0)
        self.assertGreaterEqual(out["held"], 1)
        props = self.room.optimizer_proposals(self.actor)["proposals"]
        blob = str(props)
        self.assertNotIn("ghp_1234567890abcdef", blob)
        self.assertNotIn("a@b.example", blob)
        again = self.room.optimizer_run(
            self.actor, src, canonical={"price": "$9"},
            safe_keys=["model"], today="2026-12-15")
        self.assertEqual(again["proposals"], 0)  # fingerprint dedupe

    def test_held_never_auto_decide_returns_patch(self):
        self.room.optimizer_run(
            self.actor, [{"name": "b.md", "text": "price: $5\n"}],
            canonical={"price": "$9"}, today="2026-12-15")
        held = self.room.optimizer_proposals(self.actor, "held")["proposals"]
        self.assertEqual(len(held), 1)
        out = self.room.optimizer_decide(self.actor, held[0]["id"], True)
        self.assertEqual(out["status"], "approved")
        self.assertFalse(out["applied"])
        self.assertIn("+$9", out["patch"].replace("price: ", ""))
        with self.assertRaises(ValueError):
            self.room.optimizer_decide(self.actor, held[0]["id"], True)
        audit = self.room.optimizer_audit(self.actor)["audit"]
        self.assertTrue(any(a["action"] == "proposal_approved" for a in audit))

    def test_canonical_corrections_threshold_and_tick(self):
        from kevoroom.optimizer import canonical_from_corrections, should_run
        from datetime import datetime
        canon = canonical_from_corrections(
            [{"key": "tone", "value": "short", "count": 3},
             {"key": "rare", "value": "x", "count": 1}])
        self.assertEqual(canon, {"tone": "short"})
        self.assertFalse(should_run(None, datetime(2026, 12, 15, 1)))
        self.assertTrue(should_run(None, datetime(2026, 12, 15, 3)))
        ts = datetime(2026, 12, 15, 3).timestamp()
        self.assertFalse(should_run(ts, datetime(2026, 12, 15, 4)))

class OptimizerReviewFixTest(unittest.TestCase):
    def test_redaction_shapes(self):
        from kevoroom.optimizer import redact
        for line in ("access_token: abc123", "client_secret: xyz",
                     "private_key: -----", "password is hunter2",
                     "deadbeef" * 5, "DEADBEEF" * 5,
                     "https://hooks.example/webhook/abc"):
            out = redact(line)
            for secret in ("abc123", "xyz", "hunter2", "deadbeef", "DEADBEEF"):
                self.assertNotIn(secret, out, line)
    def test_string_corrections_below_threshold_ignored(self):
        from kevoroom.optimizer import canonical_from_corrections
        self.assertEqual(canonical_from_corrections(["tone: short"]), {})
        with self.assertRaises(ValueError):
            canonical_from_corrections({"tone": "short"})
