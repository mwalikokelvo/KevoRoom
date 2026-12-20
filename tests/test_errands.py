import tempfile, time, unittest
from kevoroom.errands import (Store, link_card, refund_card, timed_card,
    approve, preapprove, revoke_preapproval, record_check, mark_sent,
    finish, due, run_due)

class Errands(unittest.TestCase):
    def setUp(self): self.s = Store(tempfile.mktemp())
    def test_link_dedupe_and_watch(self):
        c, n = link_card(self.s, url="https://www.instagram.com/reel/ABC/?igsh=x&utm_source=y", why="house", watch="price")
        self.assertTrue(n); self.assertNotIn("igsh", c["url"])
        self.assertTrue(c["route"].startswith("public_fetch"))
        c2, n2 = link_card(self.s, url="https://www.instagram.com/reel/ABC")
        self.assertFalse(n2); self.assertEqual(c2["id"], c["id"])
        self.assertFalse(record_check(self.s, c, "$950k"))
        self.assertTrue(record_check(self.s, c, "$900k"))
    def test_refund_needs_facts_and_approval(self):
        with self.assertRaises(ValueError): refund_card(self.s, "X", "", "")
        r, _ = refund_card(self.s, "Example", "Two items were missing.", "receipt.jpg")
        with self.assertRaises(PermissionError): mark_sent(self.s, r, "x")
        approve(self.s, r); mark_sent(self.s, r, "id1")
        self.assertEqual(r["status"], "waiting_reply")
    def test_preapproval_acts_alone(self):
        preapprove(self.s, "refund"); preapprove(self.s, "timed")
        r, _ = refund_card(self.s, "Shop", "Item arrived broken.", "photo.jpg")
        self.assertEqual(r["status"], "approved")
        sent = []
        out = run_due(self.s, {"refund": lambda c: sent.append(c["draft"]) or "receipt-1"})
        self.assertEqual(out, [(r["id"], "sent")]); self.assertIn("broken", sent[0])
        revoke_preapproval(self.s, "refund")
        r2, _ = refund_card(self.s, "Other", "Wrong size sent.", "label.jpg")
        self.assertEqual(r2["status"], "awaiting_approval")
    def test_timed_verified_or_unknown_never_retried(self):
        with self.assertRaises(ValueError): timed_card(self.s, "x", "buy", 1, "y")
        preapprove(self.s, "timed")
        t, _ = timed_card(self.s, "charger", "stop", int(time.time())-1, "Not Charging")
        out = run_due(self.s, {"timed": lambda c: "Status: Not Charging"})
        self.assertEqual(out, [(t["id"], "done")])
        t2, _ = timed_card(self.s, "trial", "cancel", int(time.time())-1, "Cancelled")
        run_due(self.s, {"timed": lambda c: (_ for _ in ()).throw(TimeoutError("x"))})
        self.assertEqual(t2["status"], "unknown")
        self.assertNotIn(t2, due(self.s, 9999999999))
    def test_watch_runs_and_reports_change(self):
        c, _ = link_card(self.s, url="https://example.com/house", watch="price", interval_h=1)
        c["next_check"] = 1; self.s.save()
        self.assertEqual(run_due(self.s, {"link": lambda c: "$900k"}, now=10),
                         [(c["id"], "checked")])
if __name__ == "__main__": unittest.main()
