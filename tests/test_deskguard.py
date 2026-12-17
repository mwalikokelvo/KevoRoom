import unittest
from kevoroom.deskguard import (BoundApproval, HeadlessApproval, FollowUp,
    uncertain_outcome, visible_effect, check_gateway_url,
    gateway_key_cleared, refuse_weak_key_store, login_start_may_listen,
    clipboard_restore, estimate_hour)

D = (0, 0, 1920, 1080, 1.0)
class Bound(unittest.TestCase):
    def test_allow_once_and_focus_recheck(self):
        a = BoundApproval(["type hi", "press enter"], "w1", D, ["f1", "f2"], now=0)
        self.assertEqual(a.next_step("w1", D, "f1", now=1)[0], "type hi")
        step, err = a.next_step("w2", D, "f2", now=2)  # focus moved silently
        self.assertIsNone(step); self.assertIn("another window", err)
        self.assertEqual(a.remaining(), ["press enter"])
    def test_expiry_is_not_consent_and_display_drift(self):
        a = BoundApproval(["click"], "w1", D, ["f"], ttl=30, now=0)
        self.assertIn("not consent", a.next_step("w1", D, "f", now=31)[1])
        b = BoundApproval(["click"], "w1", D, ["f"], now=0)
        self.assertIn("display changed",
                      b.next_step("w1", (0, 0, 1280, 720, 1.0), "f", now=1)[1])
    def test_target_changed_and_consumed(self):
        a = BoundApproval(["click"], "w1", D, ["f"], now=0)
        self.assertIn("target changed", a.next_step("w1", D, "g", now=1)[1])
        b = BoundApproval(["click"], "w1", D, ["f"], now=0)
        b.next_step("w1", D, "f", now=1)
        self.assertIn("allow-once", b.next_step("w1", D, "f", now=2)[1])
    def test_uncertain_never_retries(self):
        self.assertFalse(uncertain_outcome()["retry"])
    def test_visible_effect_area_local_not_proof(self):
        self.assertTrue(visible_effect("a", "a", "a")["skip_dependent"])
        r = visible_effect("a", "b", "b")
        self.assertEqual(r["effect"], "seen"); self.assertFalse(r["proof_of_success"])

class Headless(unittest.TestCase):
    def test_fresh_code_tty_only(self):
        h = HeadlessApproval(["type secret-ish text"])
        self.assertTrue(any("type secret" in l for l in h.prompt_lines()))
        self.assertFalse(h.answer("yes", source="stdin")[0])
        h2 = HeadlessApproval(["click"]); self.assertTrue(h2.answer(h2.code)[0])
        self.assertFalse(h2.answer(h2.code)[0])  # single use
        h3 = HeadlessApproval(["click"], has_tty=False)
        self.assertFalse(h3.answer(h3.code)[0])

class Hygiene(unittest.TestCase):
    def test_gateway_url_rules(self):
        self.assertTrue(check_gateway_url("http://127.0.0.1:11434")[0])
        self.assertFalse(check_gateway_url("http://example.com")[0])
        self.assertFalse(check_gateway_url("https://u:p@example.com")[0])
        self.assertFalse(check_gateway_url("https://example.com/?k=1")[0])
        self.assertTrue(check_gateway_url("https://example.com/v1")[0])
    def test_key_cleared_on_root_change_not_slash(self):
        self.assertFalse(gateway_key_cleared("https://a.com/v1", "https://a.com/v1/"))
        self.assertTrue(gateway_key_cleared("https://a.com/v1", "https://b.com/v1"))
        self.assertTrue(gateway_key_cleared("https://a.com/v1", "https://a.com/v2"))
    def test_weak_store_and_login_never_listens(self):
        self.assertTrue(refuse_weak_key_store("basic_text"))
        self.assertFalse(refuse_weak_key_store("keychain"))
        self.assertFalse(login_start_may_listen(True, True))
        self.assertTrue(login_start_may_listen(False, True))
    def test_clipboard_restore_unless_new_copy(self):
        self.assertEqual(clipboard_restore("old", "pasted", "pasted"), "old")
        self.assertEqual(clipboard_restore("old", "new", "pasted"), "new")
    def test_follow_up_window_and_clear(self):
        f = FollowUp(); f.scrolled("down", now=0)
        self.assertEqual(f.a_little_more(now=10), ("down", 200))
        f.other_command(); self.assertEqual(f.a_little_more(now=11), (None, 0))
        f.scrolled("up", now=0); self.assertEqual(f.a_little_more(now=99), (None, 0))
    def test_cost_local_zero_and_sharing_charges(self):
        self.assertEqual(estimate_hour(local=True)["usd"], 0.0)
        r = estimate_hour("regular", sharing_minutes=60, rate_per_minute=0.05)
        self.assertEqual(r["usd"], 3.0); self.assertTrue(r["estimate"])

if __name__ == "__main__":
    unittest.main()
