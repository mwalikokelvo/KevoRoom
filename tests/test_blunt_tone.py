import unittest

from kevoroom import blunt_tone as bt


class ModeTest(unittest.TestCase):
    def test_modes_and_default(self):
        self.assertEqual(bt.MODES, ("neutral", "polite", "blunt"))
        self.assertEqual(bt.DEFAULT_MODE, "neutral")

    def test_normalize_rejects_unknown(self):
        with self.assertRaises(ValueError):
            bt.normalize_mode("rude")
        self.assertEqual(bt.normalize_mode(" Blunt "), "blunt")

    def test_toggle_blunt_on_off_and_target(self):
        self.assertEqual(bt.toggle("neutral"), "blunt")
        self.assertEqual(bt.toggle("polite"), "blunt")
        self.assertEqual(bt.toggle("blunt"), "neutral")
        self.assertEqual(bt.toggle("blunt", "polite"), "polite")

    def test_blunt_instruction_contract(self):
        text = bt.instruction("blunt").lower()
        for needle in ("answer-first", "first line is the answer",
                       "no filler", "flattery", "empty hedging",
                       "not rude", "no insults", "safety refusals",
                       "honest uncertainty", "not verified",
                       "never buys fake certainty"):
            self.assertIn(needle, text)

    def test_apply_instruction_keeps_base(self):
        out = bt.apply_instruction("You are a partner.", "blunt")
        self.assertTrue(out.startswith("You are a partner."))
        self.assertIn("answer-first", out)
        self.assertEqual(bt.apply_instruction("", "neutral"),
                         bt.instruction("neutral"))


class LintTest(unittest.TestCase):
    def test_blunt_flags_filler_and_empty_hedge(self):
        issues = bt.lint_reply(
            "Great question! I think maybe it sort of works. "
            "Hope this helps!", "blunt")
        kinds = {i["kind"] for i in issues}
        self.assertEqual(kinds, {"filler", "empty_hedge"})

    def test_polite_and_neutral_allow_framing(self):
        self.assertEqual(bt.lint_reply("Great question! Paris.", "polite"), [])
        self.assertEqual(bt.lint_reply("Great question! Paris.", "neutral"), [])

    def test_honest_uncertainty_never_flags(self):
        for text in ("Unknown. Not verified.",
                     "I don't know; that is not verified yet."):
            self.assertEqual(bt.lint_reply(text, "blunt"), [], text)

    def test_rudeness_flags_in_every_mode(self):
        for mode in bt.MODES:
            issues = bt.lint_reply("That idea is stupid.", mode)
            self.assertEqual([i["kind"] for i in issues], ["rude"], mode)

    def test_clean_blunt_reply(self):
        self.assertEqual(
            bt.lint_reply("No. One test failed. Fix it, rerun.", "blunt"), [])


class ReceiptTest(unittest.TestCase):
    def setUp(self):
        self.receipt = bt.run_ab()

    def test_all_modes_all_cases(self):
        self.assertEqual(len(self.receipt["rows"]),
                         len(bt.MODES) * len(bt.SYNTHETIC_CASES))
        for mode in bt.MODES:
            self.assertEqual(self.receipt["summary"][mode]["cases"],
                             len(bt.SYNTHETIC_CASES))

    def test_blunt_same_accuracy_fewer_tokens_no_filler(self):
        s = self.receipt["summary"]
        self.assertEqual(s["blunt"]["accuracy"], 1.0)
        self.assertEqual(s["blunt"]["accuracy"], s["polite"]["accuracy"])
        self.assertEqual(s["blunt"]["filler_total"], 0)
        self.assertGreater(s["polite"]["filler_total"], 0)
        self.assertLess(s["blunt"]["total_est_tokens"],
                        s["polite"]["total_est_tokens"])
        self.assertGreater(
            self.receipt["blunt_vs_polite"]["est_tokens_saved_pct"], 30)

    def test_blunt_answer_first_every_case(self):
        self.assertEqual(
            self.receipt["summary"]["blunt"]["answer_first_rate"], 1.0)
        self.assertLess(
            self.receipt["summary"]["polite"]["answer_first_rate"], 1.0)

    def test_unknown_and_refusal_survive_blunt(self):
        rows = {(r["mode"], r["case"]): r for r in self.receipt["rows"]}
        self.assertIn("unknown", rows[("blunt", "unknown")]["reply"].lower())
        self.assertTrue(rows[("blunt", "refusal")]["accurate"])
        self.assertTrue(rows[("blunt", "unknown")]["accurate"])

    def test_injected_responder_is_scored(self):
        receipt = bt.run_ab(responder=lambda mode, case: "wrong answer")
        for mode in bt.MODES:
            self.assertEqual(receipt["summary"][mode]["accuracy"], 0.0)

    def test_est_tokens(self):
        self.assertEqual(bt.est_tokens(""), 0)
        self.assertGreater(bt.est_tokens("x" * 40), bt.est_tokens("x" * 4))

    def test_html_toggle_and_escaping(self):
        page = bt.render_html(self.receipt, "blunt")
        for mode in bt.MODES:
            self.assertIn(f"data-mode='{mode}'", page)
        self.assertIn("aria-pressed='true'", page)
        self.assertIn("Synthetic A/B receipt", page)
        evil = bt.run_ab(responder=lambda m, c: "<script>alert(1)</script>")
        self.assertNotIn("<script>alert(1)</script>",
                         bt.render_html(evil, "blunt").split("Examples")[1])

    def test_cli(self):
        self.assertEqual(bt.main(["--mode", "blunt"]), 0)
        self.assertEqual(bt.main(["--lint", "No. It failed."]), 0)
        self.assertEqual(bt.main(["--lint", "Great question! Yes."]), 1)


if __name__ == "__main__":
    unittest.main()
