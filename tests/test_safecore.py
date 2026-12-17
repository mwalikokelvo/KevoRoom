import unittest

from kevoroom.desk import classify_step
from kevoroom.foldmap import check_typed_ports
from kevoroom.safecore import (
    BudgetPause, ChallengePause, RateLedger, action_speed,
    cart_confirmation, catalog_staleness, consent, delete_plan,
    form_readback, launched_app_identity, license_entry, masking_plan,
    park_dialog, privacy_handoff_notice, provider_badge,
    read_only_connector_scope, retention_decision, spoken_readonly)


class SharingVerbs(unittest.TestCase):
    def test_three_languages(self):
        for text in ("give her access to the folder",
                     "anyone with the link can view",
                     "make this public", "add him as editor",
                     "comparte el documento con ella",
                     "dar acceso al archivo", "hacerlo público",
                     "cualquiera con el enlace",
                     "partager le dossier", "donner accès au fichier",
                     "rendre public", "toute personne ayant le lien"):
            self.assertEqual(classify_step(text), "approval", text)

    def test_reads_stay_reads(self):
        self.assertIsNone(classify_step("show who has access"))
        self.assertIsNone(classify_step("read the email"))


class PauseAndPark(unittest.TestCase):
    def test_challenge_pauses_and_needs_user_and_clear_screen(self):
        p = ChallengePause()
        out = p.observe("Sign in - I'm not a robot")
        self.assertEqual((out["state"], out["act"]), ("paused_for_user", False))
        self.assertFalse(p.resume(False, "welcome")["act"])
        self.assertFalse(p.resume(True, "enter your password")["act"])
        self.assertTrue(p.resume(True, "your dashboard")["act"])

    def test_dialog_park_presses_nothing(self):
        out = park_dialog("export", "Overwrite existing file?", step=3)
        self.assertEqual(out["state"], "parked")
        self.assertFalse(out["act"])
        self.assertIn("Overwrite", out["say"])


class Masking(unittest.TestCase):
    def test_password_and_filled_values_masked_labels_stay(self):
        out = masking_plan([
            {"kind": "password", "label": "Password", "bbox": [0, 0, 10, 5]},
            {"kind": "text", "label": "Name", "value": "x", "bbox": [0, 9, 10, 5]},
            {"kind": "text", "label": "City", "value": "", "bbox": [0, 20, 10, 5]},
            {"kind": "label", "label": "Welcome"}])
        self.assertTrue(out["share"])
        self.assertEqual(len(out["masks"]), 2)

    def test_unlocatable_secret_blocks_screenshot(self):
        out = masking_plan([{"kind": "password", "label": "Password"}])
        self.assertFalse(out["share"])


class DeleteAndCart(unittest.TestCase):
    def test_trash_default_permanent_harder(self):
        self.assertEqual(delete_plan("notes.txt")["action"], "trash")
        self.assertIsNone(delete_plan("notes.txt", permanent=True,
                                      typed_confirmation="yes")["action"])
        self.assertEqual(delete_plan("notes.txt", permanent=True,
                                     typed_confirmation="notes.txt")["action"],
                         "delete_permanently")

    def test_cart_needs_every_fact_and_stops_at_basket(self):
        out = cart_confirmation([{"item": "Book", "quantity": 2,
                                  "price": 12.5, "seller": "Shop"}])
        self.assertEqual(out["total"], 25.0)
        self.assertTrue(out["terminal"])
        self.assertFalse(out["checkout"])
        for bad in ({"item": "B", "quantity": 1, "seller": "S"},
                    {"item": "B", "quantity": 0, "price": 1, "seller": "S"},
                    {"item": "B", "quantity": 1, "price": 1},
                    {"item": "B", "quantity": 1, "price": -1, "seller": "S"}):
            with self.assertRaises(ValueError):
                cart_confirmation([bad])


class SpeechAndForm(unittest.TestCase):
    def test_readonly_names_source_no_confirm_mutation_refused(self):
        out = spoken_readonly("read the article", "Library", "Chapter 2")
        self.assertFalse(out["needs_confirmation"])
        self.assertIn("Library", out["say"])
        with self.assertRaises(ValueError):
            spoken_readonly("send the article", "Library", "Chapter 2")

    def test_readback_hides_secrets(self):
        out = form_readback([
            {"label": "Name", "value": "Owner"},
            {"label": "Password", "kind": "password", "value": "hunter2x"},
            {"label": "City", "required": True}])
        self.assertNotIn("hunter2x", out["say"])
        self.assertEqual(out["missing"], ["City"])
        self.assertFalse(out["submitted"])


class SpeedBudgetConsent(unittest.TestCase):
    def test_fast_never_skips_a_gate(self):
        self.assertEqual(action_speed("fast", "scroll down")["speed"], "fast")
        out = action_speed("fast", "delete the file")
        self.assertEqual(out["speed"], "deliberate")
        self.assertFalse(out["approval_skipped"])
        with self.assertRaises(ValueError):
            action_speed("turbo")

    def test_half_budget_pauses_until_yes_cap_is_hard(self):
        b = BudgetPause(100)
        self.assertTrue(b.spend(40)["act"])
        self.assertEqual(b.spend(10)["state"], "paused_half")
        self.assertFalse(b.acknowledge(False)["act"])
        self.assertTrue(b.acknowledge(True)["act"])
        self.assertEqual(b.spend(50)["state"], "stopped")

    def test_enter_is_never_consent(self):
        for no in ("", None, "\n", "maybe", "ok", "sure whatever", "no"):
            self.assertFalse(consent(no), repr(no))
        for yes in ("yes", "Sí", "oui", "go ahead"):
            self.assertTrue(consent(yes), yes)


class PrivacyScopesBadgesRetention(unittest.TestCase):
    def test_handoff(self):
        self.assertFalse(privacy_handoff_notice("local", "B", ["notes"])["allowed"])
        out = privacy_handoff_notice("local", "A", ["notes"])
        self.assertTrue(out["needs_confirmation"])
        self.assertFalse(privacy_handoff_notice("A", "local", ["x"])["notice_needed"])

    def test_read_only_scope_template(self):
        self.assertTrue(read_only_connector_scope(
            "mail", ["mail.read", "mail.search"])["read_only"])
        with self.assertRaises(ValueError):
            read_only_connector_scope("mail", ["mail.read", "mail.send"])

    def test_badges(self):
        self.assertFalse(provider_badge("x", "mock")["live"])
        self.assertIn("MOCK", provider_badge("x", "mock")["badge"])
        self.assertFalse(provider_badge("x", "live")["live"])
        self.assertTrue(provider_badge("x", "live", 100, now=200)["live"])
        self.assertFalse(provider_badge("x", "live", 0, now=90000)["live"])

    def test_retention(self):
        self.assertFalse(retention_decision("screenshots", 8)["keep"])
        self.assertTrue(retention_decision("notes", 9999)["keep"])
        self.assertFalse(retention_decision("credentials", 0)["keep"])
        with self.assertRaises(ValueError):
            retention_decision("mystery", 1)


class LedgerIdentityLicense(unittest.TestCase):
    def test_ledger_within_tier_and_honest_unknowns(self):
        led = RateLedger()
        led.record("a", "A", 90, limit=100, resets_at=5000, now=1000)
        led.record("b", "A", 10, limit=100, resets_at=5000, now=1000)
        led.record("c", "B", 0, limit=999, resets_at=5000, now=1000)
        led.record("d", "A", 5, now=1000)  # no limit observed
        self.assertEqual(led.failover("a", now=1000), ["b"])
        self.assertIsNone(led.capacity("d", now=1000)["remaining"])
        self.assertIn("UNVERIFIED", led.capacity("a", now=6000)["badge"])
        with self.assertRaises(ValueError):
            led.record("a", "B", 1)

    def test_catalog_staleness(self):
        self.assertTrue(catalog_staleness(None)["stale"])
        self.assertFalse(catalog_staleness(100, now=200)["stale"])
        self.assertTrue(catalog_staleness(0, now=90000)["stale"])

    def test_identity(self):
        self.assertTrue(launched_app_identity(
            {"id": "app.exe"}, {"id": "app.exe", "title": "anything"})["act"])
        self.assertFalse(launched_app_identity(
            {"id": "app.exe"}, {"id": "evil.exe", "title": "app"})["act"])
        self.assertFalse(launched_app_identity({"id": "a"}, {})["act"])
        self.assertFalse(launched_app_identity(
            {"id": "a", "sha256": "1"}, {"id": "a", "sha256": "2"})["act"])

    def test_license_ledger(self):
        self.assertTrue(license_entry("pdf.js", "4", "Apache-2.0", "mozilla",
                                      True, notice="NOTICE")["bundled"])
        with self.assertRaises(ValueError):
            license_entry("x", "1", "MIT", "s", True)
        with self.assertRaises(ValueError):
            license_entry("x", "1", "unknown", "s", False)


class TypedPorts(unittest.TestCase):
    NODES = [{"id": "a", "ports": {"out": {"title": "text"}}},
             {"id": "b", "ports": {"in": {"title": "text"}}},
             {"id": "c", "ports": {"in": {"n": "number"}}}]

    def test_matching_wire(self):
        out = check_typed_ports(self.NODES, [{"from": "a", "to": "b"}])
        self.assertEqual(out["wires"][0]["type"], "text")

    def test_mismatch_undeclared_and_secret_refused(self):
        with self.assertRaises(ValueError):
            check_typed_ports(self.NODES, [{"from": "a", "to": "c"}])
        with self.assertRaises(ValueError):
            check_typed_ports(self.NODES, [{"from": "a", "to": "b",
                                            "to_port": "nope"}])
        with self.assertRaises(ValueError):
            check_typed_ports(
                [{"id": "x", "ports": {"out": {"k": "secret"}}},
                 {"id": "b", "ports": {"in": {"t": "any"}}}],
                [{"from": "x", "to": "b"}])


if __name__ == "__main__":
    unittest.main()
