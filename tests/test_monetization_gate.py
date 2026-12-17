import unittest

from kevoroom.monetization_gate import (
    break_even, churn_math, demo_claim_check, distribution_needed,
    honest_mrr, lockin_check, request_decision, unpark_check,
    validation_check)


class Parked(unittest.TestCase):
    def test_default_parked(self):
        self.assertTrue(unpark_check()["parked"])

    def test_user_word_alone_not_enough(self):
        r = unpark_check(user_decided=True)
        self.assertTrue(r["parked"]); self.assertIn("business_plan", r["missing"])

    def test_all_conditions(self):
        self.assertFalse(unpark_check(*[True] * 7)["parked"])

    def test_refusals(self):
        for k in ("lock existing free", "ads", "guaranteed-income",
                  "rent_tomorrow", "sell_user_data"):
            self.assertFalse(request_decision(k)["allowed"], k)


class Validation(unittest.TestCase):
    def v(self, **kw):
        d = dict(idea="x", audience="bakers", problem="orders by phone",
                 evidence_tier="ai_idea")
        d.update(kw); return validation_check(**d)

    def test_ai_idea_is_hypothesis(self):
        r = self.v(evidence_count=1000)
        self.assertEqual(r["stage"], "hypothesis"); self.assertFalse(r["can_build"])

    def test_waitlist_not_payment(self):
        self.assertFalse(self.v(evidence_tier="waitlist",
                                evidence_count=500)["can_build"])

    def test_one_idea_only(self):
        self.assertEqual(self.v(ideas_in_flight=5, evidence_tier="paid",
                                evidence_count=3,
                                current_workaround="paper")["stage"],
                         "scattered")

    def test_paid_needs_workaround(self):
        self.assertFalse(self.v(evidence_tier="paid",
                                evidence_count=3)["can_build"])
        self.assertTrue(self.v(evidence_tier="paid", evidence_count=3,
                               current_workaround="paper ledger")["can_build"])


class Arithmetic(unittest.TestCase):
    def test_video_number_net(self):
        # $29 x 100, Solo all-in fee 5.7% + $0.30/sale (docs, Dec 17 2026).
        r = honest_mrr(29, 100, fee_pct=5.7, fee_fixed=0.30)
        self.assertEqual(r["gross"], 2900.0)
        self.assertEqual(r["costs"]["payment_fees"], 195.30)
        self.assertEqual(r["net_before_unlisted"], 2704.70)
        self.assertTrue(any("tax" in s for s in r["still_owed_or_unlisted"]))

    def test_no_invented_exchange_rate(self):
        with self.assertRaises(ValueError):
            honest_mrr(29, 100, other_currency_costs={"EUR": 29})

    def test_refunds_fees_stay(self):
        r = honest_mrr(29, 100, fee_pct=5.7, fee_fixed=0.30, refund_pct=10)
        self.assertEqual(r["costs"]["payment_fees"], 195.30)
        self.assertLess(r["net_before_unlisted"], 2704.70)

    def test_churn_replacement(self):
        self.assertEqual(churn_math(100)["verdict"], "UNVERIFIED")
        r = churn_math(100, 10, net_per_customer=20, acquisition_cost=250)
        self.assertEqual(r["replace_per_month"], 10)
        self.assertEqual(r["lifetime_months"], 10)
        self.assertFalse(r["cac_ok"])

    def test_distribution(self):
        self.assertEqual(distribution_needed(100)["verdict"], "UNVERIFIED")
        self.assertEqual(distribution_needed(100, 2)
                         ["qualified_visitors_needed"], 5000)
        self.assertEqual(distribution_needed(100, 1)
                         ["qualified_visitors_needed"], 10000)

    def test_break_even_and_never(self):
        self.assertEqual(break_even(29, 5.7, 0.30, platform_monthly=29)
                         ["customers_to_break_even"], 2)
        self.assertEqual(break_even(5, variable_per_customer=6)["verdict"],
                         "never")

    def test_bad_numbers(self):
        for f in (lambda: honest_mrr("29", 100),
                  lambda: honest_mrr(29, -1),
                  lambda: churn_math(100, 101),
                  lambda: honest_mrr(float("nan"), 1)):
            with self.assertRaises(ValueError):
                f()


class LockinAndClaims(unittest.TestCase):
    def test_codunk_shape_fails(self):
        r = lockin_check(code_export=False, domain_owned=True,
                         code_reviewable=False, survives_cancellation=False)
        self.assertFalse(r["ok"])
        self.assertIn("code_export", r["failed"])
        self.assertIn("data_export", r["unknown_UNVERIFIED"])

    def test_unknown_never_passes(self):
        self.assertFalse(lockin_check(code_export=True)["ok"])
        self.assertTrue(lockin_check(*[True] * 7)["ok"])

    def test_demo_flags(self):
        r = demo_claim_check(paid_promotion=True, timeline_days=1)
        self.assertFalse(r["trust_as_evidence"]); self.assertEqual(len(r["flags"]), 4)


if __name__ == "__main__":
    unittest.main()
