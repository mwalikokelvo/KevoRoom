import unittest

from kevoroom.numbered import MAX_CONTROLS, NumberedControls, SafetySettings
from kevoroom.pill import PillBoard


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def ctl(name, x, y, role="button", **extra):
    return {"name": name, "role": role, "center": [x, y], **extra}


class NumberedTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.n = NumberedControls(now=self.clock)

    def register(self, controls=None, window="mail-window"):
        return self.n.register(window, controls if controls is not None else [
            ctl("Send", 100, 100), ctl("Archive", 200, 100),
            ctl("Settings", 300, 100)])

    def test_register_numbers_and_cap_48(self):
        snap = self.register()
        self.assertEqual(snap["count"], 3)
        self.assertEqual([b["number"] for b in self.n.badges()], [1, 2, 3])
        many = [ctl(f"Item {i}", 40 * i, 40 * (i % 7))
                for i in range(MAX_CONTROLS + 5)]
        snap = self.register(many)
        self.assertEqual(snap["count"], MAX_CONTROLS)
        self.assertEqual([s["reason"] for s in snap["skipped"]],
                         ["over_cap"] * 5)

    def test_duplicate_names_all_skipped(self):
        snap = self.register([ctl("Delete", 0, 0), ctl("delete", 200, 0),
                              ctl("Keep", 400, 0)])
        self.assertEqual([b["name"] for b in self.n.badges()], ["Keep"])
        self.assertEqual([s["reason"] for s in snap["skipped"]],
                         ["duplicate_name"] * 2)

    def test_overlapping_badge_skipped_first_kept(self):
        snap = self.register([ctl("Send", 100, 100),
                              ctl("Send now", 110, 105),
                              ctl("Archive", 300, 100)])
        self.assertEqual([b["name"] for b in self.n.badges()],
                         ["Send", "Archive"])
        self.assertEqual(snap["skipped"], [{"reason": "overlapping_badge"}])

    def test_editable_and_password_excluded(self):
        snap = self.register([
            ctl("Search mail", 0, 0, role="textbox"),
            ctl("Password", 200, 0, role="password"),
            ctl("Secret field", 400, 0, type="password"),
            ctl("Notes", 600, 0, editable=True),
            ctl("Email address", 700, 0, type="email"),
            ctl("Rich text", 750, 0, contenteditable=True),
            ctl("Send", 800, 0),
            ctl("Greyed out", 900, 0, disabled=True)])
        self.assertEqual([b["name"] for b in self.n.badges()], ["Send"])
        self.assertEqual([s["reason"] for s in snap["skipped"]],
                         ["editable_or_password"] * 6 + ["disabled"])

    def test_malformed_and_unnamed_skipped(self):
        snap = self.register([{"name": "", "center": [0, 0]},
                              {"name": "No centre"},
                              {"name": "Bad centre", "center": [True, 0]},
                              "not-a-dict", ctl("Send", 500, 0)])
        self.assertEqual(snap["count"], 1)
        self.assertEqual(len(snap["skipped"]), 4)

    def test_expiry_20s_refuses_and_clears(self):
        self.register()
        self.clock.t += 19.9
        self.assertEqual(self.n.snapshot()["count"], 3)
        self.clock.t += 0.1
        self.assertEqual(self.n.snapshot()["count"], 0)
        with self.assertRaises(ValueError):
            self.n.select(1)
        self.register()
        self.clock.t += 21
        with self.assertRaises(ValueError):
            self.n.select(1)

    def test_select_preview_consumes_list(self):
        self.register()
        preview = self.n.select(2)
        self.assertEqual(preview["name"], "Archive")
        self.assertEqual(preview["window_id"], "mail-window")
        self.assertTrue(preview["requires_explicit_approval"])
        self.assertFalse(preview["approved"])
        self.assertEqual(self.n.snapshot()["count"], 0)
        with self.assertRaises(ValueError):
            self.n.select(2)  # consumed: no second use

    def test_wrong_number_refused_list_kept_for_retry(self):
        self.register()
        for bad in (0, 4, "2", True, 2.0, None):
            with self.assertRaises(ValueError):
                self.n.select(bad)
        self.assertEqual(self.n.snapshot()["count"], 3)
        self.assertEqual(self.n.select(1)["name"], "Send")

    def test_approval_always_required_even_reduced(self):
        self.n.settings.set_approval_mode("reduced")
        self.register()
        preview = self.n.select(1)
        self.assertEqual(preview["approval_mode"], "reduced")
        self.assertTrue(preview["requires_explicit_approval"])
        with self.assertRaises(ValueError):
            self.n.settings.set_approval_mode("never-ask")

    def test_hide_stop_and_window_change_clear(self):
        self.register()
        self.assertEqual(self.n.hide()["count"], 0)
        self.register()
        self.assertEqual(self.n.stop()["count"], 0)
        self.register()
        self.assertEqual(self.n.window_changed("mail-window")["count"], 3)
        self.assertEqual(self.n.window_changed("browser-window")["count"], 0)
        with self.assertRaises(ValueError):
            self.n.select(1)

    def test_names_not_shared_with_model_by_default(self):
        self.register()
        view = self.n.model_view()
        self.assertEqual(len(view), 3)
        self.assertTrue(all("name" not in item for item in view))
        self.assertNotIn("Send", str(self.n.snapshot()))
        self.n.settings.set_share_names(True)
        self.assertEqual(self.n.model_view()[0]["name"], "Send")

    def test_model_cannot_select_or_change_settings(self):
        self.register()
        with self.assertRaises(PermissionError):
            self.n.select(1, actor="model")
        with self.assertRaises(PermissionError):
            self.n.settings.set_approval_mode("reduced", actor="model")
        with self.assertRaises(PermissionError):
            self.n.settings.set_share_names(True, actor="model")
        with self.assertRaises(PermissionError):
            self.n.provider_changed("other", actor="model")
        self.assertEqual(self.n.snapshot()["count"], 3)  # untouched

    def test_provider_change_resets_and_clears(self):
        self.n.settings.set_approval_mode("reduced")
        self.n.settings.set_share_names(True)
        self.register()
        snap = self.n.provider_changed("openrouter")
        self.assertEqual(snap["approval_mode"], "ask-sensitive")
        self.assertFalse(snap["share_names"])
        self.assertEqual(snap["provider"], "openrouter")
        self.assertEqual(snap["count"], 0)
        # Reconnecting to the same provider resets too.
        self.n.settings.set_approval_mode("reduced")
        self.n.settings.set_share_names(True)
        snap = self.n.connection_changed("openrouter")
        self.assertEqual(snap["approval_mode"], "ask-sensitive")
        self.assertFalse(snap["share_names"])

    def test_settings_validation(self):
        s = SafetySettings()
        self.assertEqual(s.snapshot(), {"provider": "local",
                                        "approval_mode": "ask-sensitive",
                                        "share_names": False})
        with self.assertRaises(ValueError):
            s.set_share_names("yes")
        with self.assertRaises(ValueError):
            s.provider_changed("has spaces and a key-like tail " * 3)
        with self.assertRaises(ValueError):
            self.n.register("", [ctl("Send", 0, 0)])
        with self.assertRaises(ValueError):
            self.n.register("w", "not-a-list")


class PillWiringTest(unittest.TestCase):
    def test_pill_numbered_provider_reset_and_kill(self):
        clock = Clock()
        p = PillBoard(now=clock)
        p.set_approval_mode("reduced")
        p.set_share_names(True)
        snap = p.register_numbered("mail-window",
                                   [ctl("Send", 0, 0), ctl("Archive", 200, 0)])
        self.assertEqual(snap["numbered"]["count"], 2)
        self.assertNotIn("Send", str(p.snapshot()))  # names stay local
        snap = p.provider_changed("gemini-live")
        self.assertEqual(snap["approval_mode"], "ask-sensitive")
        self.assertFalse(snap["share_names"])
        self.assertEqual(snap["numbered"]["count"], 0)
        p.register_numbered("mail-window", [ctl("Send", 0, 0)])
        preview = p.select_numbered(1)
        self.assertTrue(preview["requires_explicit_approval"])
        p.register_numbered("mail-window", [ctl("Send", 0, 0)])
        p.set_approval_mode("reduced")
        snap = p.kill()
        self.assertEqual(snap["numbered"]["count"], 0)
        self.assertEqual(snap["approval_mode"], "ask-sensitive")
        self.assertEqual(snap["action_mode"], "dry-run")


if __name__ == "__main__":
    unittest.main()
