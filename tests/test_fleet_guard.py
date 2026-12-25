import unittest
from kevoroom.fleet_guard import (ack_roster, check_routine, judge_receipt,
                                  runaway_decision, strip_stale,
                                  update_may_restart)

SPEC = {"model": "auto:mausbot", "timezone": "America/Chicago",
        "daily_cap": 4, "time_budget_s": 900, "token_budget": 100000}
RECEIPT = {"routine": "digest", "started_at": "t0", "finished_at": "t1",
           "model": "auto:mausbot", "tools_available": True,
           "outcome": "done", "evidence": "pr#1"}

class FleetGuard(unittest.TestCase):
    def test_unpinned_routine_blocked(self):
        self.assertEqual(check_routine(SPEC), [])
        self.assertIn("model not pinned", check_routine({**SPEC, "model": None}))
        self.assertIn("daily_cap missing or invalid",
                      check_routine({**SPEC, "daily_cap": 0}))
    def test_receipt_or_fail(self):
        self.assertEqual(judge_receipt(None)["verdict"], "failed")
        self.assertEqual(judge_receipt({**RECEIPT, "evidence": ""})["verdict"], "failed")
        self.assertEqual(judge_receipt(RECEIPT)["verdict"], "ok")
    def test_blind_must_declare_and_not_claim_live(self):
        blind = {**RECEIPT, "tools_available": False}
        self.assertEqual(judge_receipt(blind)["verdict"], "failed")
        declared = {**blind, "blind_declared": True}
        self.assertEqual(judge_receipt(declared)["verdict"], "blind-ok")
        lying = {**declared, "claims_live_counts": True}
        self.assertEqual(judge_receipt(lying)["verdict"], "failed")
    def test_runaway_auto_pauses(self):
        self.assertFalse(runaway_decision(SPEC, 60)["pause_routine"])
        self.assertTrue(runaway_decision(SPEC, 3600)["pause_routine"])
        self.assertTrue(runaway_decision(SPEC, 60, 200000)["pause_routine"])
    def test_strip_stale_counts_and_copies(self):
        cfg = {"soul": "old-soul", "paths": ["C:/old", "C:/new"],
               "nested": {"ref": "old-soul", "keep": 1}}
        clean, n = strip_stale(cfg, {"old-soul", "C:/old"})
        self.assertEqual(n, 3)
        self.assertEqual(clean, {"paths": ["C:/new"], "nested": {"keep": 1}})
        self.assertIn("soul", cfg)  # input untouched
    def test_ack_roster_and_update_restart(self):
        r = ack_roster([{"name": "A", "brief_ack": True}, {"name": "B"}])
        self.assertEqual(r["owed"], ["B"]); self.assertFalse(r["complete"])
        self.assertFalse(update_may_restart(["digest"])["restart"])
        self.assertTrue(update_may_restart([])["restart"])

if __name__ == "__main__":
    unittest.main()
