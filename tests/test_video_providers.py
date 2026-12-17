import unittest
from kevoroom.video_providers import (CATALOGUE, QuotaLedger, check_job,
                                      prompt_pack, real_clips, recommend)

T = "2026-12-17"


class Catalogue(unittest.TestCase):
    def test_eight_claims_plus_local_none_true_as_stated(self):
        self.assertEqual(len(CATALOGUE), 9)
        for pid, e in CATALOGUE.items():
            if pid != "local":
                self.assertNotEqual(e["verdict"], "true", pid)
                self.assertTrue(e["claim"] and e["reality"], pid)

    def test_credits_are_not_videos(self):
        self.assertEqual(real_clips(CATALOGUE["vidu"]), 4)       # not 50
        self.assertEqual(real_clips(CATALOGUE["google_flow"]), 5)  # per day
        self.assertIsNone(real_clips(CATALOGUE["pavo"]))         # not unlimited
        self.assertIsNone(real_clips(CATALOGUE["vheer"]))

    def test_commercial_gate(self):
        for pid in ("vidu", "dola", "digen", "google_flow", "pavo"):
            ok, _ = check_job(pid, commercial=True, today=T)
            self.assertFalse(ok, pid)
        self.assertTrue(check_job("local", commercial=True, today=T)[0])
        self.assertTrue(check_job("vheer", commercial=True, today=T)[0])

    def test_private_gate(self):
        for pid in ("google_flow", "vidu", "digen", "taaft", "pavo"):
            self.assertFalse(check_job(pid, private=True, today=T)[0], pid)
        self.assertTrue(check_job("local", private=True, today=T)[0])

    def test_no_evasion_no_automation_without_api(self):
        self.assertFalse(check_job("vidu", account="second", today=T)[0])
        self.assertFalse(check_job("taaft", automation=True, today=T)[0])
        self.assertFalse(check_job("google_vids", automation=True, today=T)[0])

    def test_stale_entry_refused_local_never(self):
        self.assertFalse(check_job("vidu", today="2027-03-01")[0])
        self.assertTrue(check_job("local", today="2027-03-01")[0])

    def test_local_first(self):
        r = recommend(commercial=True, private=True, today=T)
        self.assertEqual(r[0]["id"], "local")
        self.assertTrue(r[0]["allowed"])

    def test_prompt_pack_manual(self):
        p = prompt_pack("taaft", [{"visual": "sunrise over hills"}])
        self.assertIn("manual", p["route"])
        self.assertTrue(p["provenance_required"])


class Ledger(unittest.TestCase):
    def test_reserve_commit_no_rollover(self):
        led = QuotaLedger()
        self.assertTrue(led.reserve("google_flow", 50, today=T)[0])
        self.assertFalse(led.reserve("google_flow", 10, today=T)[0])
        led.commit("google_flow", 50, 50, today=T)
        self.assertEqual(led.remaining("google_flow", today=T), 0)
        self.assertEqual(led.remaining("google_flow", today="2026-12-18"), 50)

    def test_unknown_stays_spent_until_reconciled(self):
        led = QuotaLedger()
        led.reserve("vidu", 10, today=T)
        led.unknown("vidu", 10, today=T)
        self.assertEqual(led.remaining("vidu", today=T), 30)
        led.reconcile("vidu", 10, was_spent=False, today=T)
        self.assertEqual(led.remaining("vidu", today=T), 40)

    def test_unpublished_quota_never_invented(self):
        led = QuotaLedger()
        self.assertIsNone(led.remaining("pavo", today=T))

    def test_second_account_refused(self):
        led = QuotaLedger()
        led.reserve("vidu", 10, today=T)
        with self.assertRaises(ValueError):
            led.reserve("vidu", 10, today=T, account="alt")

    def test_bad_amounts(self):
        led = QuotaLedger()
        for a in (0, -5, True, "10"):
            self.assertFalse(led.reserve("vidu", a, today=T)[0])


if __name__ == "__main__":
    unittest.main()
