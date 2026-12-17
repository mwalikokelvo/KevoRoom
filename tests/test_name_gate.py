import copy
import unittest

from kevoroom.name_gate import (FREE_MOVES, MAX_AGE_DAYS, REQUIRED_CHECKS,
                                SEED_RECORDS, analyze_name, evaluate,
                                evasion_check, request_decision,
                                validate_record)

TODAY = "2026-12-17"
SEED = {r["name"]: r for r in SEED_RECORDS}


def clean_record(name="Zorvane", when=TODAY, status="none_found"):
    return {"name": name, "scope": "private", "checks": [
        {"category": c, "status": status, "source": "primary check",
         "date": when, "note": "checked, nothing exact found"}
        for c in REQUIRED_CHECKS]}


class SchemaTest(unittest.TestCase):
    def test_seed_six_names_valid_and_complete(self):
        self.assertEqual(set(SEED), {"Kevo", "KevoRoom", "AnF", "AnFBooks",
                                     "AnFSpanish", "Always&Forever"})
        for r in SEED_RECORDS:
            validate_record(r, today=TODAY)
            self.assertEqual({c["category"] for c in r["checks"]},
                             set(REQUIRED_CHECKS), r["name"])
            self.assertTrue(r["risk_private"] and r["risk_public"])

    def test_clear_and_available_are_not_statuses(self):
        for bad in ("clear", "available", "claimable", "safe", "free"):
            r = clean_record(status=bad)
            with self.assertRaises(ValueError):
                validate_record(r, today=TODAY)

    def test_404_cannot_claim_available_or_claimable(self):
        r = clean_record()
        r["checks"][0].update(status="none_found", claim="available",
                              note="RDAP 404")
        with self.assertRaises(ValueError):
            validate_record(r, today=TODAY)
        r["checks"][0]["primary_confirmation"] = {
            "method": "web_search", "source": "search", "date": TODAY}
        with self.assertRaises(ValueError):  # wrong kind of confirmation
            validate_record(r, today=TODAY)
        r["checks"][0]["primary_confirmation"]["method"] = \
            "registrar_checkout"
        validate_record(r, today=TODAY)

    def test_trademark_clear_needs_attorney_opinion(self):
        r = clean_record()
        r["checks"][2].update(claim="trademark_clear",
                              primary_confirmation={
                                  "method": "registrar_checkout",
                                  "source": "x", "date": TODAY})
        with self.assertRaises(ValueError):
            validate_record(r, today=TODAY)

    def test_future_and_malformed_checks_refused(self):
        with self.assertRaises(ValueError):
            validate_record(clean_record(when="2027-01-01"), today=TODAY)
        for mutate in (lambda r: r.update(scope="store"),
                       lambda r: r.update(checks=[]),
                       lambda r: r["checks"][0].update(category="vibes"),
                       lambda r: r["checks"][0].update(source=""),
                       lambda r: r["checks"][0].update(date="soon")):
            r = clean_record(); mutate(r)
            with self.assertRaises(ValueError):
                validate_record(r, today=TODAY)


class ScopeTest(unittest.TestCase):
    def test_private_is_record_and_caveats_even_for_kevo(self):
        out = evaluate(SEED["Kevo"], today=TODAY)
        self.assertTrue(out["allowed"])
        self.assertEqual(out["verdict"], "private_recorded")
        self.assertFalse(out["legal_advice"])
        text = " ".join(out["warnings"])
        self.assertIn("4604831", text)
        self.assertIn("not abandonment", text)
        self.assertIn("BLOCKED", text)

    def test_public_branding_needs_explicit_acknowledgement(self):
        out = evaluate(SEED["KevoRoom"], surface="public_repo", today=TODAY)
        self.assertFalse(out["allowed"])
        # truthy strings are not the user's acknowledgement
        out = evaluate(SEED["KevoRoom"], surface="donation_page",
                       today=TODAY, user_acknowledged_risk="yes")
        self.assertFalse(out["allowed"])
        out = evaluate(SEED["KevoRoom"], surface="public_release",
                       today=TODAY, user_acknowledged_risk=True)
        self.assertTrue(out["allowed"])
        self.assertEqual(out["verdict"], "public_branding_warning")
        self.assertIn("never a clearance", out["reason"])

    def test_surface_wins_over_modest_intention(self):
        out = evaluate(SEED["AnFSpanish"], intended_scope="private",
                       surface="public_store", today=TODAY,
                       user_acknowledged_risk=True)
        self.assertEqual(out["scope"], "commercial")
        self.assertFalse(out["allowed"])

    def test_commercial_refused_for_every_current_name(self):
        for surface in ("public_store", "merch", "paid_product",
                        "public_launch"):
            for r in SEED_RECORDS:
                out = evaluate(r, surface=surface, today=TODAY,
                               user_acknowledged_risk=True,
                               user_decided_spending=True)
                self.assertFalse(out["allowed"], (r["name"], surface))
                self.assertTrue(any("attorney" in b for b in out["blockers"]))
                self.assertTrue(any("UNVERIFIED" in b
                                    for b in out["blockers"]))

    def test_unverified_never_passes_even_with_attorney_record(self):
        r = clean_record()
        r["checks"][3]["status"] = "blocked"
        r["attorney_clearance"] = {
            "counsel_ref": "counsel-1", "opinion_ref": "op-1",
            "date": TODAY, "scope_covered": ["commercial"],
            "collisions_reviewed": []}
        out = evaluate(r, surface="merch", today=TODAY,
                       user_decided_spending=True)
        self.assertFalse(out["allowed"])

    def test_commercial_only_notes_attorney_record_present(self):
        r = clean_record()
        r["checks"][0]["status"] = "exact"
        r["attorney_clearance"] = {
            "counsel_ref": "counsel-1", "opinion_ref": "op-1",
            "date": TODAY, "scope_covered": ["commercial"],
            "collisions_reviewed": []}
        # exact collision not shown reviewed -> refused
        self.assertFalse(evaluate(r, surface="merch", today=TODAY,
                                  user_decided_spending=True)["allowed"])
        r["attorney_clearance"]["collisions_reviewed"] = ["domains_rdap"]
        # spending is still the user's decision
        self.assertFalse(evaluate(r, surface="merch", today=TODAY)["allowed"])
        out = evaluate(r, surface="merch", today=TODAY,
                       user_decided_spending=True)
        self.assertTrue(out["allowed"])
        self.assertEqual(out["verdict"], "attorney_record_present")
        self.assertIn("cleared nothing", out["reason"])

    def test_missing_and_stale_refuse_public(self):
        r = clean_record(); r["checks"] = r["checks"][:-1]
        out = evaluate(r, surface="website", today=TODAY,
                       user_acknowledged_risk=True)
        self.assertFalse(out["allowed"])
        self.assertEqual(out["missing"], ["pronunciation_speech"])
        old = clean_record(when="2026-09-01")  # > 90 days before Dec 17
        out = evaluate(old, surface="website", today=TODAY,
                       user_acknowledged_risk=True)
        self.assertFalse(out["allowed"])
        self.assertEqual(len(out["stale"]), len(REQUIRED_CHECKS))
        self.assertEqual(MAX_AGE_DAYS, 90)
        # private still records it, with the staleness named
        out = evaluate(old, today=TODAY)
        self.assertTrue(out["allowed"] and out["stale"])

    def test_fresh_none_found_added_does_not_mask_exact(self):
        r = copy.deepcopy(SEED["Kevo"])
        r["checks"].append({"category": "app_stores",
                            "status": "none_found", "source": "one search",
                            "date": TODAY, "note": "did not see it"})
        out = evaluate(r, surface="public_repo", today=TODAY)
        self.assertFalse(out["allowed"])
        self.assertIn("app_stores", out["exact_categories"])


class AnalysisTest(unittest.TestCase):
    def test_descriptive_tails_and_contained_marks(self):
        self.assertTrue(any("contains KEVO whole" in w
                            for w in analyze_name("KevoRoom")))
        self.assertTrue(any("descriptive tail" in w
                            for w in analyze_name("KevoRoom")))
        self.assertTrue(any("contains ANF whole" in w
                            for w in analyze_name("AnFSpanish")))
        self.assertTrue(any("descriptive tail" in w
                            for w in analyze_name("AnFBooks")))

    def test_speech_warnings(self):
        self.assertTrue(any("speech" in w for w in analyze_name("AnF")))
        self.assertTrue(any("&" in w for w in analyze_name("Always&Forever")))

    def test_evasion_misspellings_refused(self):
        for bad in ("Keevo", "Kev0", "Kevoo", "Kevo", "ANF", "anf",
                    "Kavo", "Kevo-", "KevoRoom2", "GetKevo", "AnFPro"):
            self.assertFalse(evasion_check(bad)["allowed"], bad)
        out = evasion_check("Zorvane")
        self.assertIsNone(out["allowed"])  # not clearance either
        self.assertIn("not clearance", out["reason"])

    def test_refused_routes(self):
        for kind in ("squatting", "impersonation",
                     "trademark-evading misspelling", "purchase domain",
                     "sign-up", "reserve_handle", "auto_create_org",
                     "register_trademark", "registered_symbol"):
            self.assertFalse(request_decision(kind)["allowed"], kind)
        self.assertIsNone(request_decision("check_a_name")["allowed"])


class EvidenceTest(unittest.TestCase):
    def test_anfbooks_com_flag_is_a_question_not_an_accusation(self):
        flag = " ".join(SEED["AnFBooks"]["flags"])
        self.assertIn("2026-11-23", flag)
        self.assertIn("registrant unknown", flag)
        self.assertIn("ask the user", flag)

    def test_honest_bands_and_caveats(self):
        self.assertIn("highest", SEED["Kevo"]["risk_public"])
        self.assertIn("cleanest", SEED["AnFSpanish"]["risk_public"])
        self.assertIn("weak to own", SEED["Always&Forever"]["risk_public"])
        for r in SEED_RECORDS:  # every name carries its unknowns
            statuses = {c["status"] for c in r["checks"]}
            self.assertTrue({"unverified", "blocked"} <= statuses, r["name"])

    def test_free_moves_are_users_call_and_unautomated(self):
        text = " ".join(m["move"] + m["decision"] for m in FREE_MOVES)
        self.assertIn("alwaysnforever", text)
        self.assertIn("no auto-create", text)
        self.assertIn("no-spending", text)
        self.assertIn("anfbooks.com", text)


if __name__ == "__main__":
    unittest.main()
