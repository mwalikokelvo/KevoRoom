import unittest
from kevoroom.reel_studio import (captions, export_metadata, render_plan,
                                  validate_storyboard, validate_style_sheet,
                                  validate_workspace)

SHEET = {"name": "Always&Forever original", "palette": {"bg": "#123456"},
         "type": {"font": "sans"}, "transitions": ["cut"],
         "caption_style": {"size": 42},
         "provenance": "original style, mechanisms learned only, not a clone"}
SCENES = [{"visual": "hook", "duration_s": 3, "tts": "own_voice"},
          {"visual": "point", "duration_s": 5, "tts": "kokoro"}]


class ReelStudio(unittest.TestCase):
    def test_style_ok_and_clone_refused(self):
        self.assertEqual(validate_style_sheet(SHEET), [])
        bad = dict(SHEET, provenance="clone that creator")
        self.assertTrue(validate_style_sheet(bad))

    def test_storyboard_edge_tts_refused(self):
        self.assertEqual(validate_storyboard(SCENES), [])
        bad = [dict(SCENES[0], tts="edge-tts")]
        self.assertTrue(any("Edge-TTS" in p for p in validate_storyboard(bad)))

    def test_captions_srt_vtt(self):
        words = [{"word": "hello", "start": 0, "end": .5},
                 {"word": "world", "start": .5, "end": 1}]
        self.assertIn("00:00:00,000 --> 00:00:01,000", captions(words))
        self.assertTrue(captions(words, "vtt").startswith("WEBVTT"))

    def test_export_and_workspace_and_plan(self):
        m = export_metadata("T", "D", ["#Faith"], [
            {"name": "a.mp4", "licence": "own", "source": "camera"}])
        self.assertTrue(m["ready"])
        self.assertEqual(validate_workspace(["raw", "style", "export"]), [])
        plan = render_plan(SCENES, SHEET)
        self.assertFalse(plan["execute"])
        self.assertEqual(plan["total_s"], 8)


if __name__ == "__main__":
    unittest.main()

class ReelStudioFixes(unittest.TestCase):
    def test_variants(self):
        for tool in ("EdgeTTS", " edge-tts ", "microsoft edge tts"):
            m = export_metadata("T", "D", [], [{"name": "a", "licence": "x",
                "source": "y", "tool": tool}])
            self.assertFalse(m["ready"], tool)
        bad = dict(SHEET, provenance="original clone of creator X, not my own")
        self.assertTrue(validate_style_sheet(bad))
        self.assertTrue(validate_storyboard(
            [{"visual": "x", "duration_s": float("nan")}]))
        self.assertTrue(validate_storyboard(
            [{"visual": "x", "duration_s": True}]))
        self.assertNotIn("-", captions(
            [{"word": "x", "start": -1, "end": 0}]).split("-->")[0][-3:])
