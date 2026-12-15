import unittest
from kevoroom.voiceguide import parse_command, guide_label, confirm


class VoiceGuide(unittest.TestCase):
    def test_dictation_queued_not_executed(self):
        c = parse_command("Type, I just built an app")
        self.assertEqual(c["kind"], "dictation")
        self.assertTrue(c["queued"])

    def test_open_close_tab(self):
        self.assertEqual(parse_command("open a new tab")["kind"], "open")
        c = parse_command("close that tab")
        self.assertEqual((c["kind"], c["target"]), ("close", "tab"))
        self.assertFalse(c["needs_confirmation"])

    def test_close_app_needs_confirmation(self):
        c = parse_command("close Notepad")
        self.assertTrue(c["needs_confirmation"])
        self.assertFalse(confirm(c, "yes"))
        self.assertTrue(confirm(c, "confirm"))

    def test_click_dont_save_middle_gated(self):
        c = parse_command("click don't save middle button")
        self.assertEqual(c["target"], "don't save")
        self.assertEqual(c["position"], "middle")
        self.assertTrue(c["needs_confirmation"])

    def test_guide_question_points_not_acts(self):
        c = parse_command("how do I click don't save?")
        self.assertEqual(c["kind"], "guide")
        self.assertFalse(c["needs_confirmation"])
        self.assertEqual(guide_label("don't save middle button"),
                         "Click don't save, middle button")

    def test_search(self):
        c = parse_command("open Google Chrome and search YouTube for lo-fi music")
        self.assertEqual((c["kind"], c["site"], c["query"]),
                         ("search", "youtube", "lo-fi music"))

    def test_ambiguous_clarifies(self):
        self.assertEqual(parse_command("do the thing")["kind"], "clarify")
        self.assertEqual(parse_command("")["kind"], "clarify")


if __name__ == "__main__":
    unittest.main()
