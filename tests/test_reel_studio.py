import unittest
from kevoroom.reel_studio import (captions, export_metadata, render_plan,
                                  render_receipt, style_rule_pack, validate_storyboard,
                                  validate_style_sheet, validate_workspace,
                                  validate_workspace_contract)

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


class StyleRulePackAndReceipt(unittest.TestCase):
    SHEET2 = dict(SHEET, cuts="hard cut on the beat",
                  motion="ease-out rise, no bounce clone",
                  sound="dialogue or ambient/foley hit")
    PROJECT = {
        "folders": ["raw", "style-reference", "export"],
        "style_sheet": SHEET2, "format": "long",
        "scenes": [
            {"visual": "presenter talks", "duration_s": 30,
             "sound": "dialogue", "tts": "piper"},
            {"visual": "workshop", "duration_s": 20, "sound": "foley",
             "mouth_closed": True}],
        "tracks": {"en": True, "es": True},
        "tools": ["piper", "whisper", "ffmpeg"],
        "owner_face": False, "owner_voice": False, "owner_tap": False,
        "flow_credits_today": 10,
    }

    def test_workspace_contract(self):
        self.assertEqual(validate_workspace_contract(
            ["raw/", "style", "export"]), [])
        self.assertTrue(validate_workspace_contract(["raw", "export"]))

    def test_style_md_pack_and_clone_refused(self):
        md, problems = style_rule_pack(self.SHEET2)
        self.assertEqual(problems, [])
        self.assertIn("always-on rule", md)
        self.assertIn("silent = reject", md)
        md2, bad = style_rule_pack(dict(self.SHEET2,
                                        provenance="clone that creator"))
        self.assertEqual(md2, "")
        self.assertTrue(bad)

    def test_receipt_happy_and_upload_needs_tap(self):
        r = render_receipt(self.PROJECT)
        self.assertEqual(r["problems"], [])
        self.assertTrue(r["ready_to_render"])
        self.assertFalse(r["upload_ready"])  # no owner tap yet
        r2 = render_receipt(dict(self.PROJECT, owner_tap=True))
        self.assertTrue(r2["upload_ready"])
        self.assertFalse(r2["execute"])

    def test_receipt_gates(self):
        silent = dict(self.PROJECT, scenes=[
            {"visual": "x", "duration_s": 5, "sound": "silent"}])
        self.assertTrue(any("sound-always" in p
                            for p in render_receipt(silent)["problems"]))
        narr = dict(self.PROJECT, scenes=[
            {"visual": "x", "duration_s": 5, "sound": "ambient",
             "mouth_closed": True, "narration": "invented"}])
        self.assertTrue(any("invented narration" in p
                            for p in render_receipt(narr)["problems"]))
        short = dict(self.PROJECT, format="short")
        self.assertTrue(any("long-first" in p
                            for p in render_receipt(short)["problems"]))
        ok_short = dict(self.PROJECT, format="short", long_id="long-1",
                        long_duration_s=600, source_range=[10, 55])
        self.assertEqual(render_receipt(ok_short)["problems"], [])
        no_es = dict(self.PROJECT, tracks={"en": True})
        self.assertTrue(any("ES" in p
                            for p in render_receipt(no_es)["problems"]))
        edge = dict(self.PROJECT, tools=["edge-tts"])
        self.assertTrue(any("Edge-TTS refused" in p
                            for p in render_receipt(edge)["problems"]))
        hf = dict(self.PROJECT, tools=["hyperframes"])
        self.assertTrue(any("telemetry" in p
                            for p in render_receipt(hf)["problems"]))
        hf_ok = dict(self.PROJECT, tools=["hyperframes", "ffmpeg"],
                     telemetry_disabled=True)
        self.assertEqual(render_receipt(hf_ok)["problems"], [])
        face = dict(self.PROJECT, owner_face=True)
        self.assertTrue(render_receipt(face)["problems"])
        flow = dict(self.PROJECT, flow_credits_today=51)
        self.assertTrue(any("50 credits" in p
                            for p in render_receipt(flow)["problems"]))
