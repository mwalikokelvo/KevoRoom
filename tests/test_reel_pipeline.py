import json
import unittest

from kevoroom import reel_pipeline as rp

SHA = "a" * 64


def words(spec):
    return [{"word": w, "start": s, "end": e} for w, s, e in spec]


EN = words([("Umm", 0.0, 0.4), ("faith", 0.5, 0.9), ("grows", 0.95, 1.3),
            ("daily.", 1.35, 1.8), ("Prayer", 3.4, 3.8),
            ("keeps", 3.85, 4.2), ("us", 4.25, 4.4),
            ("steady.", 4.45, 5.0)])
ES = words([("Pues", 0.0, 0.3), ("¿cómo", 0.35, 0.7), ("estás", 0.75, 1.1),
            ("hoy,", 1.15, 1.4), ("niño?", 1.45, 1.9),
            ("¡Muy", 3.2, 3.5), ("bien,", 3.55, 3.9),
            ("gracias.", 3.95, 4.5)])


def plan(ws=EN, lang="en", **kw):
    return rp.propose_cut_plan("raw/talk.mp4", SHA, ws, language=lang, **kw)


class ProbeTest(unittest.TestCase):
    def test_argv_and_parse_rotation(self):
        self.assertEqual(rp.ffprobe_argv("raw/a.mp4")[0], "ffprobe")
        p = rp.parse_ffprobe({
            "format": {"duration": "12.5"},
            "streams": [
                {"codec_type": "video", "codec_name": "h264", "width": 1920,
                 "height": 1080, "avg_frame_rate": "30000/1001",
                 "side_data_list": [{"rotation": -90}]},
                {"codec_type": "audio", "codec_name": "aac",
                 "sample_rate": "48000", "channels": 2}]})
        self.assertEqual(p["problems"], [])
        self.assertEqual(p["video"]["rotation"], 270)
        self.assertEqual((p["video"]["display_width"],
                          p["video"]["display_height"]), (1080, 1920))
        self.assertTrue(p["vertical"])
        self.assertAlmostEqual(p["video"]["fps"], 29.97, places=2)
        self.assertEqual(p["audio"]["sample_rate"], 48000)

    def test_missing_audio_is_a_problem(self):
        p = rp.parse_ffprobe({"format": {"duration": "3"}, "streams": [
            {"codec_type": "video", "width": 9, "height": 16}]})
        self.assertTrue(any("audio" in x for x in p["problems"]))


class SttTest(unittest.TestCase):
    def test_local_default_multilingual(self):
        s = rp.stt_plan("raw/talk.wav", language="es")
        self.assertEqual(s["problems"], [])
        self.assertTrue(s["local"])
        self.assertIn("ggml-small.bin", " ".join(s["argv"]))
        self.assertFalse(s["execute"])

    def test_accuracy_model(self):
        self.assertEqual(rp.stt_plan("raw/a.wav", accuracy=True)["model"],
                         "large-v3-turbo-q5_0")

    def test_english_only_model_refused_for_spanish(self):
        s = rp.stt_plan("raw/a.wav", language="es", model="small.en")
        self.assertIsNone(s["argv"])
        self.assertIn("multilingual", s["problems"][0])

    def test_cloud_refused_by_default_and_half_opt_in(self):
        for kw in ({}, {"cloud_opt_in": True}, {"privacy_ack": True}):
            s = rp.stt_plan("raw/a.wav", engine="cloud", **kw)
            self.assertIsNone(s["argv"])
            self.assertIn("refused by default", s["problems"][0])

    def test_cloud_only_with_both_and_clip_scoped(self):
        s = rp.stt_plan("raw/a.wav", engine="cloud", cloud_opt_in=True,
                        privacy_ack=True)
        self.assertEqual(s["problems"], [])
        self.assertEqual(s["scope"], "this clip only")
        self.assertIsNone(s["argv"])  # spec only, no upload, no key

    def test_word_schema_and_editable_transcript(self):
        self.assertEqual(rp.validate_words(ES), [])
        self.assertTrue(rp.validate_words(
            words([("a", 1.0, 0.5)])))
        self.assertTrue(rp.validate_words(
            words([("a", 0, 1), ("b", 0.5, 1.5)])))
        out = rp.apply_transcript_edits(ES, {1: "¿Cómo"})
        self.assertEqual(out["words"][1]["word"], "¿Cómo")
        self.assertEqual(out["words"][1]["start"], ES[1]["start"])


class CutPlanTest(unittest.TestCase):
    def test_pause_pad_keeps_air(self):
        p = plan()
        pause = [c for c in p["cuts"] if c["kind"] == "pause"][0]
        self.assertEqual(pause["start"], 1.87)   # 1.8 + 70ms
        self.assertEqual(pause["end"], 3.33)     # 3.4 - 70ms
        self.assertEqual(p["status"], "proposed")
        json.dumps(p)  # EDL is JSON

    def test_pad_outside_60_80ms_refused(self):
        self.assertEqual(plan(pad=0.0)["status"], "invalid")

    def test_filler_flagged_never_auto_cut(self):
        p = plan()
        filler = [c for c in p["cuts"] if c["kind"] == "filler"][0]
        self.assertEqual(filler["decision"], "flagged")
        approved = rp.approve_plan(p)["plan"]
        kept = [c for c in approved["cuts"] if c["kind"] == "filler"][0]
        self.assertEqual(kept["decision"], "kept")
        self.assertEqual(approved["keep_segments"][0]["start"], 0.0)
        cut = rp.approve_plan(p, accept_cut_ids=[filler["id"]])["plan"]
        self.assertEqual(cut["keep_segments"][0]["start"], 0.4)

    def test_spanish_pues_low_confidence(self):
        p = plan(ES, "es")
        f = [c for c in p["cuts"] if c["kind"] == "filler"][0]
        self.assertEqual((f["text"], f["confidence"]), ("Pues", "low"))

    def test_retake_proposed_not_dropped(self):
        ws = words([("Faith", 0, .4), ("grows", .45, .8), ("every", .85, 1.2),
                    ("single", 1.25, 1.6), ("day.", 1.65, 2.0),
                    ("Faith", 3, 3.4), ("grows", 3.45, 3.8),
                    ("every", 3.85, 4.2), ("single", 4.25, 4.6),
                    ("day.", 4.65, 5.0)])
        p = plan(ws)
        r = [c for c in p["cuts"] if c["kind"] == "retake"]
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]["decision"], "review")
        approved = rp.approve_plan(p)["plan"]
        self.assertEqual(approved["keep_segments"][0]["start"], 0.0)

    def test_source_hash_required(self):
        self.assertEqual(rp.propose_cut_plan("raw/a.mp4", "nope", EN)
                         ["status"], "invalid")

    def test_source_overwrite_and_escape_refused(self):
        self.assertTrue(any("overwrite" in x for x in
                            rp.output_path_problems("edit/a.mp4",
                                                    "edit/a.mp4")))
        self.assertTrue(rp.output_path_problems("raw/a.mp4", "raw/out.mp4"))
        self.assertTrue(rp.output_path_problems("raw/a.mp4",
                                                "edit/../raw/a.mp4"))
        self.assertEqual(rp.output_path_problems("raw/a.mp4",
                                                 "edit/out.mp4"), [])

    def test_revise_keep_range_and_about(self):
        p = plan()
        out = rp.revise_plan(p, "keep 0:01-0:04")
        self.assertEqual(out["problems"], [])
        self.assertEqual(out["plan"]["status"], "revised")
        self.assertFalse([c for c in out["plan"]["cuts"]
                          if c["kind"] == "pause"
                          and c["decision"] == "proposed"])
        r = rp.parse_revision("keep the part about prayer keeps", EN)
        self.assertTrue(r["ok"])
        self.assertEqual(r["start"], 3.4)

    def test_revise_honest_failure(self):
        out = rp.revise_plan(plan(), "make it punchier somehow")
        self.assertTrue(out["problems"])
        self.assertEqual(out["plan"]["status"], "proposed")
        self.assertFalse(rp.parse_revision(
            "keep the part about zebras", EN)["ok"])

    def test_drop_range_and_state_machine(self):
        p = rp.revise_plan(plan(), "drop 0:04-0:05")["plan"]
        approved = rp.approve_plan(p)["plan"]
        self.assertEqual(approved["status"], "approved")
        self.assertTrue(rp.revise_plan(approved, "keep 0:01-0:02")
                        ["problems"])
        self.assertTrue(rp.approve_plan(approved)["problems"])
        self.assertTrue(rp.approve_plan(plan(), accept_cut_ids=["c99"])
                        ["problems"])


    def test_captions_remapped_to_edited_timeline(self):
        approved = rp.approve_plan(plan())["plan"]
        ws = rp.edited_words(approved)
        # 1.46s pause removed: Prayer moves 3.4 -> ~1.94, not left late.
        prayer = [w for w in ws if w["word"] == "Prayer"][0]
        self.assertAlmostEqual(prayer["start"], 1.94, places=2)
        self.assertEqual(rp.validate_words(ws), [])
        self.assertIn("0:00:01.94", rp.ass_captions(ws)["ass"])

    def test_accepted_filler_word_leaves_captions(self):
        p = plan()
        f = [c for c in p["cuts"] if c["kind"] == "filler"][0]
        ws = rp.edited_words(rp.approve_plan(p, accept_cut_ids=[f["id"]])["plan"])
        self.assertNotIn("Umm", [w["word"] for w in ws])

class AudioTest(unittest.TestCase):
    def test_loudnorm_two_pass_linear(self):
        self.assertIn("print_format=json",
                      " ".join(rp.loudnorm_measure_argv("edit/a.mp4")))
        f = rp.loudnorm_filter({"input_i": "-20.0", "input_tp": "-9.0",
                                "input_lra": "5.0", "input_thresh": "-30.0",
                                "target_offset": "6.0"})
        self.assertTrue(f["linear"])
        self.assertIn("I=-14.0", f["filter"])
        self.assertIn("measured_I=-20.0", f["filter"])

    def test_loudnorm_says_when_not_linear(self):
        f = rp.loudnorm_filter({"input_i": -20, "input_tp": -0.5,
                                "input_lra": 5, "input_thresh": -30,
                                "target_offset": 6})
        self.assertFalse(f["linear"])
        self.assertIn("dynamic", f["note"])
        self.assertTrue(rp.loudnorm_filter({})["problems"])

    def test_audio_plan_drift_warning(self):
        a = rp.audio_plan(rp.approve_plan(plan())["plan"])
        self.assertEqual(a["loudnorm"]["sample_rate"], 48000)
        self.assertIn("drifts", a["crossfade"]["warning"])


class CaptionTest(unittest.TestCase):
    def test_ass_karaoke_safe_zone_hook_handle(self):
        out = rp.ass_captions(EN, hook="Faith grows daily",
                              handle="@alwaysnforever")
        ass = out["ass"]
        self.assertIn("PlayResX: 1080", ass)
        self.assertIn("PlayResY: 1920", ass)
        self.assertIn(r"\kf", ass)
        self.assertIn("0:00:00.00,0:00:03.00,Hook", ass)  # first 3s
        self.assertIn("@alwaysnforever", ass)
        self.assertTrue(rp.SAFE_ZONE["y_min"] <= rp.CAPTION_Y
                        <= rp.SAFE_ZONE["y_max"])
        self.assertTrue(rp.SAFE_ZONE["x_min"] <= rp.TEXT_X
                        <= rp.SAFE_ZONE["x_max"])
        self.assertGreaterEqual(out["contrast"], 4.5)

    def test_karaoke_centiseconds(self):
        ass = rp.ass_captions(words([("one", 0.0, 0.5),
                                     ("two", 0.5, 1.25)]))["ass"]
        self.assertIn(r"{\kf50}one", ass)
        self.assertIn(r"{\kf75}two", ass)

    def test_spanish_accents_preserved(self):
        ass = rp.ass_captions(ES)["ass"]
        for t in ("¿cómo", "estás", "niño?", "¡Muy"):
            self.assertIn(t, ass)

    def test_cue_limits_and_low_contrast_refused(self):
        ws = words([(f"word{i}", i * 0.3, i * 0.3 + 0.25) for i in range(12)])
        self.assertTrue(all(len(c["words"]) <= 4
                            for c in rp.caption_cues(ws)))
        self.assertTrue(rp.ass_captions(EN, fg="#777777",
                                        outline="#888888")["problems"])

    def test_qa_missing_fast_and_checklist(self):
        self.assertEqual(rp.caption_qa(EN)["coverage"], 1.0)
        cues = rp.caption_cues(EN)[:-1]
        self.assertTrue(rp.caption_qa(EN, cues)["problems"])
        fast = words([("supercalifragilistic", 0, 0.3)])
        self.assertTrue(rp.caption_qa(fast)["warnings"])
        self.assertTrue(any("accents" in x for x in
                            rp.caption_qa(ES)["check_before_post"]))


class ExportTest(unittest.TestCase):
    def setUp(self):
        self.approved = rp.approve_plan(plan())["plan"]

    def test_approval_required(self):
        e = rp.export_plan(plan(), "edit/preview.mp4")
        self.assertIsNone(e["argv"])
        self.assertIn("not approved", " ".join(e["problems"]))

    def test_render_on_yes(self):
        e = rp.export_plan(self.approved, "edit/final.mp4", kind="final")
        self.assertIsNone(e["argv"])
        self.assertIn("preview first", " ".join(e["problems"]))
        ok = rp.export_plan(self.approved, "edit/final.mp4", kind="final",
                            preview_approved=True)
        self.assertEqual(ok["size"], [1080, 1920])
        self.assertFalse(ok["execute"])

    def test_preview_small_pad_default_30fps_aac(self):
        e = rp.export_plan(self.approved, "edit/preview.mp4",
                           ass_path="edit/captions.ass")
        argv = " ".join(e["argv"])
        self.assertEqual(e["size"], [540, 960])
        for bit in ("pad=540:960", "fps=30", "aac", "48000",
                    "subtitles='edit/captions.ass'", "concat=n=2",
                    "afade"):
            self.assertIn(bit, argv)
        self.assertIn("GPL", e["encoder_licence"])

    def test_crop_warns_stretch_refused(self):
        e = rp.export_plan(self.approved, "edit/p.mp4", fit="crop")
        self.assertIn("faces", " ".join(e["warnings"]))
        self.assertTrue(rp.export_plan(self.approved, "edit/p.mp4",
                                       fit="stretch")["problems"])

    def test_unlicensed_music_blocks_licensed_ducks(self):
        e = rp.export_plan(self.approved, "edit/p.mp4",
                           music={"path": "raw/song.mp3"})
        self.assertIsNone(e["argv"])
        ok = rp.export_plan(self.approved, "edit/p.mp4", music={
            "path": "raw/bed.mp3", "licence": "CC-BY 4.0",
            "source": "artist page, downloaded 2026-12-17"})
        self.assertIn("sidechaincompress", " ".join(ok["argv"]))
        self.assertTrue(ok["music"]["ducked"])

    def test_export_cannot_overwrite_source(self):
        e = rp.export_plan(self.approved, "raw/talk.mp4")
        self.assertIsNone(e["argv"])

    def test_self_eval_unverified_and_revision_stop(self):
        ev = rp.self_eval(self.approved)
        self.assertFalse(ev["ready"])  # unmeasured is not a pass
        self.assertIn("UNVERIFIED", [c["state"] for c in ev["checks"]])
        p = dict(self.approved, revisions=3)
        self.assertIn("ask the user", rp.self_eval(p)["stop"])
        caps = rp.ass_captions(rp.edited_words(self.approved))
        ok = rp.self_eval(self.approved,
                          probe={"duration_s":
                                 self.approved["edited_duration_s"]},
                          measured_i=-14.2, caption_coverage=1.0,
                          captions=caps, source_sha256_now=SHA)
        self.assertTrue(ok["ready"], ok["checks"])


class ReviewBlockerTest(unittest.TestCase):
    """Dec 17, 2026 independent review: every hole it proved, pinned."""

    def setUp(self):
        self.approved = rp.approve_plan(plan())["plan"]

    def test_filter_injection_and_apostrophe_paths_refused(self):
        for bad in ("edit/x',negate,negate", "edit/x',negate,negate.ass",
                    "edit/x';movie=/etc/passwd.ass", "edit/it's.ass",
                    "edit/a\nb.ass", "edit/a\rb.ass", "edit/a\x00b.ass",
                    "/tmp/edit/a.ass", "../edit/a.ass", "edit/../a.ass",
                    "raw/a.ass", "C:/edit/a.ass", "edit/a.txt",
                    "edit/subtitles='x.ass"):
            e = rp.export_plan(self.approved, "edit/p.mp4", ass_path=bad)
            self.assertIsNone(e["argv"], bad)
            self.assertTrue(e["problems"], bad)
        for good in ("edit/captions.ass", "edit\\captions.ass",
                     "edit/my captions.ass", "edit/./captions.ass"):
            e = rp.export_plan(self.approved, "edit/p.mp4", ass_path=good)
            self.assertEqual(e["problems"], [], good)
        # Normalised before it reaches the filtergraph.
        e = rp.export_plan(self.approved, "edit/p.mp4",
                           ass_path="edit//./captions.ass")
        self.assertIn("subtitles='edit/captions.ass'", " ".join(e["argv"]))

    def test_control_chars_cannot_forge_ass_events(self):
        ws = words([("hola\rDialogue:", 0.0, 0.5),
                    ("mundo\nDialogue:", 0.5, 1.0),
                    ("a\x00\x1b\u202eb", 1.0, 1.5),
                    (r"{\pos(0,0)}x\N", 1.5, 2.0)])
        out = rp.ass_captions(ws, hook="hi\rDialogue: forged",
                              handle="@a\rb")
        self.assertEqual(out["problems"], [])
        ass = out["ass"]
        for c in "\r\x00\x1b\u202e":
            self.assertNotIn(c, ass)
        events = [l for l in ass.splitlines() if l.startswith("Dialogue:")]
        self.assertEqual(len(events), 2 + len(out["cues"]))
        self.assertNotIn(r"{\pos(0,0)}", ass)

    def test_all_three_colours_hex_validated(self):
        for kw in ({"highlight": "red"}, {"highlight": "#GGGGGG"},
                   {"highlight": "#FFD54A,5,5"},
                   {"highlight": "#FFD54A\nDialogue: forged"},
                   {"highlight": None}, {"fg": "white"},
                   {"outline": "#00000"}, {"highlight": "#111111"}):
            out = rp.ass_captions(EN, **kw)
            self.assertIsNone(out["ass"], kw)
            self.assertTrue(out["problems"], kw)
        self.assertEqual(rp.ass_captions(EN, fg="#FFF", outline="#000")
                         ["problems"], [])

    def test_overwrite_spellings_all_refused(self):
        for out in ("edit/./a.mp4", "edit//a.mp4", "./edit/a.mp4",
                    "edit/a.mp4.", "edit/a.mp4 ", "edit /a.mp4",
                    "EDIT/A.MP4", "edit\\a.mp4", "edit/.../a.mp4",
                    "edit/././a.mp4. "):
            self.assertTrue(any("overwrite" in x for x in
                                rp.output_path_problems("edit/a.mp4", out)),
                            out)
        for out in ("edit/.. /raw/a.mp4", "edit/a.mp4:hidden",
                    "edit/a\nb.mp4"):
            self.assertTrue(rp.output_path_problems("raw/a.mp4", out), out)
        self.assertEqual(rp.output_path_problems("raw/a.mp4",
                                                 "edit/out.mp4"), [])
        self.assertEqual(rp.output_path_problems(
            "C:/clips/raw/a.mp4", "C:/clips/edit/out.mp4"), [])
        e = rp.export_plan(dict(self.approved, source="edit/talk.mp4"),
                           "edit/./talk.mp4")
        self.assertIsNone(e["argv"])

    def assert_inside(self, layout):
        self.assertTrue(layout)
        for e in layout:
            b = e["box"]
            self.assertGreaterEqual(b["x_min"], rp.SAFE_ZONE["x_min"], e)
            self.assertLessEqual(b["x_max"], rp.SAFE_ZONE["x_max"], e)
            self.assertGreaterEqual(b["y_min"], rp.SAFE_ZONE["y_min"], e)
            self.assertLessEqual(b["y_max"], rp.SAFE_ZONE["y_max"], e)
            for line in e["lines"]:
                self.assertLessEqual(
                    rp.estimate_text_width(line, e["fontsize"]),
                    rp.SAFE_ZONE["x_max"] - rp.SAFE_ZONE["x_min"], e)

    def test_long_cue_wraps_within_safe_width(self):
        # The reviewer's case: ~926px of cue in an 823px safe width,
        # previously rendered on one unwrapped line.
        ws = words([(w, i * 0.5, i * 0.5 + 0.4) for i, w in enumerate(
            "Faith grows daily every single morning".split())])
        out = rp.ass_captions(ws)
        self.assertEqual(out["problems"], [])
        self.assertIn("WrapStyle: 0", out["ass"])
        self.assertIn(r"\N", out["ass"])          # explicit breaks
        self.assertTrue(any(len(e["lines"]) == 2 for e in out["layout"]))
        self.assert_inside(out["layout"])
        # Wide letters, caps and a hard-split single word fit too.
        ws = words([("WWWWWW", 0, .5), ("MORNING", .5, 1.0),
                    ("supercalifragilisticexpialidocious", 1.6, 2.6)])
        out = rp.ass_captions(ws)
        self.assertEqual(out["problems"], [])
        self.assert_inside(out["layout"])
        # Estimate is from above: DejaVu Bold renders this at 994px.
        self.assertGreater(rp.estimate_text_width(
            "Faith grows daily every day", 64), 994)

    def test_long_hook_wrapped_or_refused_handle_capped(self):
        out = rp.ass_captions(EN, hook="Faith grows daily every morning",
                              handle="@alwaysnforever")
        self.assertEqual(out["problems"], [])
        hook = [e for e in out["layout"] if e["kind"] == "hook"][0]
        self.assertGreaterEqual(len(hook["lines"]), 2)  # was off-frame
        handle = [e for e in out["layout"] if e["kind"] == "handle"][0]
        self.assertLessEqual(handle["box"]["y_max"],
                             rp.SAFE_ZONE["y_max"])     # was 1240+text
        self.assert_inside(out["layout"])
        too_long = rp.ass_captions(
            EN, hook=" ".join(["morning"] * 20))
        self.assertIsNone(too_long["ass"])
        self.assertIn("shorten", " ".join(too_long["problems"]))
        self.assertTrue(rp.ass_captions(
            EN, handle="@" + "w" * 60)["problems"])
        self.assertTrue(rp.ass_captions(
            words([("W" * 60, 0, 1.0)]))["problems"])

    def test_self_eval_never_hard_coded(self):
        kw = {"probe": {"duration_s": self.approved["edited_duration_s"]},
              "measured_i": -14.0, "caption_coverage": 1.0}
        ev = rp.self_eval(self.approved, **kw)
        states = {c["check"]: c["state"] for c in ev["checks"]}
        self.assertEqual(states["safe areas"], "UNVERIFIED")
        self.assertEqual(states["source untouched"], "UNVERIFIED")
        self.assertFalse(ev["ready"])
        forged = {"layout": [{"kind": "caption", "lines": ["x"],
                              "box": {"x_min": 0, "x_max": 1080,
                                      "y_min": 1000, "y_max": 1100}}]}
        ev = rp.self_eval(self.approved, captions=forged,
                          source_sha256_now="b" * 64, **kw)
        states = {c["check"]: c["state"] for c in ev["checks"]}
        self.assertEqual(states["safe areas"], "fail")
        self.assertEqual(states["source untouched"], "fail")
        caps = rp.ass_captions(rp.edited_words(self.approved))
        self.assertTrue(rp.self_eval(self.approved, captions=caps,
                                     source_sha256_now=SHA,
                                     **kw)["ready"])

    def test_stt_model_language_and_library_spec(self):
        for kw in ({"model": "../secret"}, {"model": "-m"},
                   {"model": "a/b"}, {"model": "a..b"},
                   {"language": "../es"}, {"language": "-l"},
                   {"language": "es;rm"}, {"language": "spanish"}):
            s = rp.stt_plan("raw/a.wav", **kw)
            self.assertIsNone(s["argv"], kw)
            self.assertTrue(s["problems"], kw)
        s = rp.stt_plan("raw/a.wav", engine="faster-whisper",
                        accuracy=True)
        self.assertEqual(s["problems"], [])
        self.assertIsNone(s["argv"])   # no first-party CLI exists
        self.assertEqual(s["model"], "large-v3-turbo")
        self.assertTrue(s["library"]["transcribe"]["word_timestamps"])
        self.assertIsNone(s["library"]["transcribe"]["language"])

    def test_loudnorm_nan_inf_and_music_shift_note(self):
        base = {"input_i": -20, "input_tp": -9, "input_lra": 5,
                "input_thresh": -30, "target_offset": 6}
        for bad in (float("nan"), float("inf"), float("-inf"), "nan",
                    "-inf", True):
            f = rp.loudnorm_filter(dict(base, input_i=bad))
            self.assertIsNone(f["filter"], bad)
            self.assertTrue(f["problems"], bad)
        e = rp.export_plan(self.approved, "edit/p.mp4", measured=base,
                           music={"path": "raw/bed.mp3",
                                  "licence": "CC-BY 4.0",
                                  "source": "artist page"})
        self.assertIn("re-measure", " ".join(e["warnings"]))
        self.assertIn("edited voice-only",
                      rp.audio_plan(self.approved)["loudnorm"]["measure"])

    def test_whitespace_licence_and_string_segments(self):
        e = rp.export_plan(self.approved, "edit/p.mp4", music={
            "path": "raw/bed.mp3", "licence": "   ", "source": "page"})
        self.assertIsNone(e["argv"])
        for segs in ("abc", ["x"], [None], [{"start": "0;movie=x",
                                             "end": 1}],
                     [{"start": float("nan"), "end": 1}],
                     [{"start": 2, "end": 1}],
                     [{"start": 0, "end": 2}, {"start": 1, "end": 3}],
                     []):
            e = rp.export_plan(dict(self.approved, keep_segments=segs),
                               "edit/p.mp4")
            self.assertIsNone(e["argv"], segs)
            self.assertTrue(e["problems"], segs)
        self.assertTrue(rp.export_plan("not a plan", "edit/p.mp4")
                        ["problems"])


if __name__ == "__main__":
    unittest.main()
