import unittest
from kevoroom.corrections import (mine_corrections, scan_guardrails,
                                  check_against_original)

class CorrectionsTest(unittest.TestCase):
    def test_threshold_counts_distinct_texts(self):
        texts = ["No, keep replies short please."] * 2 + \
                ["Actually, keep replies short please!", "unrelated chat"]
        out = mine_corrections(texts, min_count=3)
        self.assertEqual(out[0]["count"], 3)
        self.assertEqual(mine_corrections(texts, min_count=4), [])
    def test_one_text_cannot_mint_rule_and_secrets_redacted(self):
        out = mine_corrections(["never share api_key=supersecretvalue123 never share api_key=supersecretvalue123"])
        self.assertEqual(out, [])
        out = mine_corrections(["never share the key"] * 3)
        self.assertEqual(out[0]["kind"], "never")
        self.assertEqual(mine_corrections(["never share api_key=supersecretvalue123 please"] * 3), [])
    def test_guardrails_block_warn_pass_no_echo(self):
        bad = scan_guardrails("hello\napi_key=supersecretvalue123\n")
        self.assertEqual(bad["verdict"], "block")
        self.assertNotIn("supersecretvalue123", str(bad))
        self.assertEqual(scan_guardrails("mail me at a@b.com")["verdict"], "warn")
        self.assertEqual(scan_guardrails("plain text")["verdict"], "pass")
    def test_originality(self):
        orig = "the quick brown fox jumps over the lazy dog near the river"
        self.assertEqual(check_against_original(orig, orig)["verdict"], "too_close")
        self.assertEqual(check_against_original(
            orig, "a violet train crosses snowy mountains at dawn")["verdict"], "pass")
        with self.assertRaises(ValueError):
            check_against_original("", "x")

if __name__ == "__main__":
    unittest.main()
