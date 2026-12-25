import unittest
from kevoroom.edit_gate import *

class EditGateTests(unittest.TestCase):
    def test_reads_allow_edits_ask(self):
        self.assertEqual(decide("read")["decision"], "allow")
        self.assertEqual(decide("edit")["decision"], "ask")
        self.assertEqual(decide("shell", approved=True)["decision"], "allow")
        self.assertEqual(decide("mystery")["decision"], "ask")
    def test_env_strips_secrets(self):
        env = clean_env({"PATH": "/bin", "OPENAI_API_KEY": "x", "MY_TOKEN": "y"})
        self.assertEqual(env, {"PATH": "/bin"})
    def test_adapter_token(self):
        t = adapter_credential()
        self.assertTrue(check_adapter_token(t, t))
        self.assertFalse(check_adapter_token("no", t))
    def test_provider_rules(self):
        self.assertTrue(validate_provider("http://127.0.0.1:31415/v1", "auto")["local"])
        with self.assertRaises(ValueError):
            validate_provider("http://example.com/v1", "m")
    def test_precedence_and_body(self):
        self.assertEqual(choose_provider(True, True), "own-key")
        self.assertEqual(choose_provider(False, True), "publik")
        self.assertTrue(body_ok(MAX_BODY - 1)); self.assertFalse(body_ok(MAX_BODY))
    def test_payment_link_allowlist(self):
        ok = payment_error({"error": {"message": "top up", "top_up_url": "https://publikhq.com/billing"}})
        bad = payment_error({"error": {"message": "top up", "top_up_url": "https://publikhq.com.evil.invalid/x"}})
        self.assertIn("top_up_url", ok); self.assertNotIn("top_up_url", bad)
    def test_saved_label_and_receipt(self):
        self.assertIn("Saved", saved_key_label(True))
        r = validation_receipt(["mock"], ["live"])
        self.assertEqual(len(r["receipt"]), 16)

if __name__ == "__main__":
    unittest.main()
