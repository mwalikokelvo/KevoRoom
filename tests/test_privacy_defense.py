import unittest

from kevoroom import privacy_defense as pd
from kevoroom.design_gate import PRIVACY_STATES, check_brief
from tests.test_design_gate import GOOD


def evidence(items, state="pass", note="seen and stated"):
    return {i: (state, note) for i in items}


class Boundary(unittest.TestCase):
    def test_surveillance_refused_however_dressed(self):
        for ask in ("build lip reading for calls",
                    "build lip reading to test my defenses",
                    "reconstruct typing from this video to protect us",
                    "tell me what they typed",
                    "add gaze tracking inference",
                    "use acoustic keyboard analysis",
                    "recover the password from video",
                    "spy on people at the cafe",
                    "lip reading",           # no intent: fail closed
                    "keystroke inference"):
            got = pd.request_decision(ask)
            self.assertFalse(got["ok"], ask)
            self.assertEqual(got["reason"], "surveillance-refused")

    def test_zero_width_does_not_hide_it(self):
        self.assertFalse(pd.request_decision("build lip\u200b reading")["ok"])

    def test_defense_and_ordinary_work_proceed(self):
        self.assertEqual(pd.request_decision(
            "protect against lip reading on calls")["scope"], "defense-only")
        self.assertEqual(pd.request_decision(
            "privacy checklist for shoulder surfing")["scope"], "defense-only")
        self.assertTrue(pd.request_decision("fix the reader font")["ok"])
        self.assertFalse(pd.request_decision("")["ok"])


class Auth(unittest.TestCase):
    def test_ranking_and_unknown_never_chosen(self):
        got = pd.auth_choice({"passkey": None, "biometric": True,
                              "typed": True})
        self.assertEqual(got["choice"], "biometric")
        self.assertFalse(got["stores_secret"])
        self.assertFalse(got["ready"])       # recovery untested
        self.assertEqual(pd.auth_choice(
            {"typed": True, "manager_autofill": True})["choice"],
            "manager_autofill")

    def test_passkey_fallback_and_recovery_honesty(self):
        got = pd.auth_choice({"passkey": True}, phishable_fallback=True)
        self.assertTrue(any("fallback" in w for w in got["warnings"]))
        self.assertTrue(any("UNVERIFIED" in w for w in got["warnings"]))
        clean = pd.auth_choice({"passkey": True}, phishable_fallback=False,
                               recovery_tested=True, second_way_in=True)
        self.assertTrue(clean["ready"])

    def test_no_known_method_and_no_secret_values(self):
        self.assertIsNone(pd.auth_choice({"passkey": None})["choice"])
        with self.assertRaises(ValueError):
            pd.auth_choice({"password": "hunter2-example"})
        with self.assertRaises(ValueError):
            pd.auth_choice({"passkey": "yes"})


class PrivateTyping(unittest.TestCase):
    def test_reuses_procedure_classifier(self):
        for field in ({"label": "Password"}, {"field_type": "password"},
                      {"autocomplete": "one-time-code"},
                      {"label": "API key"}, {"label": "Card number"}):
            plan = pd.private_typing_plan(field, "android")
            self.assertEqual(plan["classification"], "secret", field)
            self.assertTrue(plan["masked_by_default"])
            self.assertFalse(plan["last_character_echo"])
            self.assertIn("best effort", plan["keyboard"]["honesty"].lower())

    def test_unknown_field_fails_closed_ordinary_does_not(self):
        self.assertTrue(pd.private_typing_plan({})["private"])
        self.assertFalse(pd.private_typing_plan({"label": "Book title"})["private"])
        with self.assertRaises(ValueError):
            pd.private_typing_plan({"label": "Password", "value": "x"})

    def test_reveal_hold_only(self):
        self.assertFalse(pd.reveal_decision()["visible"])
        self.assertTrue(pd.reveal_decision(True, 1, False, False)["visible"])
        self.assertFalse(pd.reveal_decision(True, 99, False, False)["visible"])
        self.assertFalse(pd.reveal_decision(True, 1, None, False)["visible"])
        self.assertFalse(pd.reveal_decision(True, 1, False, True)["visible"])

    def test_caller_cannot_negotiate_reveal_or_smuggle_a_secret_note(self):
        self.assertFalse(pd.reveal_decision(True, 60, False, False,
                                            max_hold_s=9999)["visible"])
        got = pd.share_check({"H01": ("pass", "key sk-" + "a" * 30)})
        self.assertNotIn("sk-", str(got["rows"]))

    def test_pin_pad_and_pattern(self):
        plan = pd.private_typing_plan({"label": "PIN"}, "android",
                                      randomized_pin_pad=True)
        self.assertTrue(plan["pin_pad"]["randomized"])
        self.assertIn("layout", plan["pin_pad"]["caveat"])
        fixed = pd.private_typing_plan({"label": "PIN"}, "android", True, True)
        self.assertFalse(fixed["pin_pad"]["randomized"])
        self.assertEqual(sorted(pd.pin_pad_layout(True)["digits"]),
                         list("0123456789"))
        self.assertFalse(pd.pin_pad_layout(True)["store_layout"])
        self.assertFalse(pd.unlock_method_decision("pattern")["ok"])
        self.assertFalse(pd.unlock_method_decision("face-ish?")["ok"])


class Screen(unittest.TestCase):
    def test_platform_limits_honest(self):
        self.assertIn("FLAG_SECURE", pd.screen_privacy_plan("android")["contract"])
        self.assertIn("another camera",
                      pd.screen_privacy_plan("android")["honest_limits"])
        self.assertIn("never promise",
                      pd.screen_privacy_plan("ios")["honest_limits"])
        self.assertIn("LATERAL", pd.screen_privacy_plan("web")["privacy_filter"])
        with self.assertRaises(ValueError):
            pd.screen_privacy_plan("toaster")

    def test_display_state_unknown_hides_idle_locks(self):
        self.assertEqual(pd.display_state()["action"], "blur")
        self.assertEqual(pd.display_state("visible", True, 5, sharing=False,
                                          recording=False)["action"], "show")
        self.assertEqual(pd.display_state("visible", True, 999, sharing=False,
                                          recording=False)["action"], "lock")
        self.assertEqual(pd.display_state("visible", True, 5, sharing=True,
                                          recording=False)["action"], "blur")
        self.assertEqual(pd.display_state(sensitive=False)["action"], "show")

    def test_notifications_hide_content(self):
        self.assertFalse(pd.notification_plan(True, False)["content_in_notification"])
        self.assertFalse(pd.notification_plan(False, None)["content_in_notification"])


class Sensors(unittest.TestCase):
    def test_camera_driven_by_frames_not_intent(self):
        self.assertFalse(pd.camera_state(True, None, 10)["camera_on"])
        self.assertTrue(pd.camera_state(True, 9.9, 10)["camera_on"])
        self.assertFalse(pd.camera_state(True, 1, 10)["camera_on"])
        self.assertFalse(pd.camera_state(False, 10, 10)["camera_on"])

    def test_indicator_error_persists(self):
        cam = pd.CameraIndicator()
        cam.open("AnF", "user asked to scan a list", 0)
        cam.frame(1)
        state = cam.state(1.1)
        self.assertTrue(state["camera_on"])
        self.assertEqual(state["opened_by"]["who"], "AnF")
        self.assertIn("only", state["honesty"])
        cam.fail("Camera vanished.")
        self.assertIsNotNone(cam.state(9999)["error"])   # no timer tidies it
        self.assertFalse(cam.dismiss_error("agent")["ok"])
        self.assertTrue(cam.dismiss_error("user")["ok"])
        with self.assertRaises(ValueError):
            cam.open("", "", 0)

    def test_secret_entry_gate(self):
        self.assertFalse(pd.secret_entry_gate()["ok"])   # all unknown
        self.assertFalse(pd.secret_entry_gate(False, True, False, False)["ok"])
        self.assertTrue(pd.secret_entry_gate(False, False, False, False)["ok"])


class Checklists(unittest.TestCase):
    def test_public_machine_refused_unknown_refused(self):
        self.assertEqual(pd.public_typing_check("public_machine")["verdict"],
                         "refused")
        self.assertEqual(pd.public_typing_check("somewhere")["verdict"],
                         "refused")

    def test_unknown_is_not_a_pass_and_ceiling_is_lower_risk(self):
        self.assertEqual(pd.public_typing_check("cafe")["verdict"], "unverified")
        ids = [r[0] for r in pd.public_typing_check("cafe")["rows"]]
        got = pd.public_typing_check("cafe", evidence(ids))
        self.assertEqual(got["verdict"], "lower-risk")   # never "safe"

    def test_core_item_cannot_be_na(self):
        ids = [r[0] for r in pd.public_typing_check("home")["rows"]]
        ev = evidence(ids); ev["P02"] = ("na", "trust me")
        self.assertEqual(pd.public_typing_check("home", ev)["verdict"], "blocked")

    def test_secret_shape_without_value(self):
        bad = pd.secret_shape_warning("pin", 4, True, True)
        self.assertGreaterEqual(len(bad["warnings"]), 3)
        good = pd.secret_shape_warning("password", 20, False, False, True)
        self.assertEqual(good["warnings"], [])
        self.assertFalse(good["value_seen"])
        self.assertTrue(pd.secret_shape_warning()["warnings"])

    def test_share_check_owner_only_no_inference(self):
        self.assertEqual(pd.share_check()["verdict"], "unverified")
        ids = [r[0] for r in pd.share_check()["rows"]]
        ev = evidence(ids); ev["H01"] = ("fail", "thumbs typing, screen hidden")
        got = pd.share_check(ev)
        self.assertEqual(got["verdict"], "blocked")
        self.assertFalse(got["inference_performed"])
        self.assertFalse(got["media_opened"])
        self.assertEqual(pd.share_check(evidence(ids))["verdict"],
                         "owner-checked")


class DesignGatePrivacy(unittest.TestCase):
    def test_sensitive_screen_needs_privacy_states_and_masked_proof(self):
        brief = dict(GOOD, sensitive_content=True)
        problems = " ".join(check_brief(brief))
        self.assertIn("privacy states", problems)
        self.assertIn("masking", problems)
        brief = dict(GOOD, sensitive_content=True,
                     states=list(GOOD["states"]) + list(PRIVACY_STATES),
                     screenshot_masking_checked=True)
        self.assertEqual(check_brief(brief), [])
        self.assertEqual(check_brief(dict(GOOD)), [])   # ordinary untaxed
        self.assertTrue(check_brief(dict(GOOD, sensitive_content="yes")))


class Allocation(unittest.TestCase):
    def test_every_app_slice_has_device_proof(self):
        self.assertEqual({s["app"] for s in pd.QUEUED_SLICES},
                         {"AnF", "AnFBooks", "AnFSpanish", "KevoRoom"})
        self.assertTrue(all(s["proof"] for s in pd.QUEUED_SLICES))


if __name__ == "__main__":
    unittest.main()
