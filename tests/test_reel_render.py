import copy
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from anfroom.reel_render import render_project, synthetic_project, _audio_receipt

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
needs_ffmpeg = unittest.skipUnless(
    FFMPEG and FFPROBE, "ffmpeg/ffprobe not installed; render UNVERIFIED")


def small(project=None):
    return project or synthetic_project()


@needs_ffmpeg
class ReelRenderExecutes(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.out = os.path.join(self.td.name, "export.mp4")

    def render(self, project=None, **kw):
        kw.setdefault("width", 270)
        kw.setdefault("height", 480)
        return render_project(small(project), self.out, **kw)

    def test_synthetic_fixture_renders_real_mp4_with_sound(self):
        r = self.render(burn_captions=True)
        self.assertTrue(r["executed"], r["problems"])
        self.assertFalse(r["upload"])
        self.assertTrue(r["captions_burned"])
        self.assertEqual(r["synthetic_scenes"], 2)
        self.assertAlmostEqual(r["duration_s"], 2.5, delta=0.6)
        self.assertGreater(r["audio_max_volume_db"], -50)
        with open(self.out, "rb") as fh:
            self.assertEqual(hashlib.sha256(fh.read()).hexdigest(),
                             r["sha256"])
        # Independent ffprobe, not the module's own word.
        probe = json.loads(subprocess.run(
            [FFPROBE, "-v", "error", "-show_streams", "-show_format",
             "-of", "json", self.out], capture_output=True, text=True,
            check=True).stdout)
        kinds = {s["codec_type"] for s in probe["streams"]}
        self.assertEqual(kinds, {"video", "audio"})
        self.assertAlmostEqual(float(probe["format"]["duration"]), 2.5,
                               delta=0.6)

    def test_real_image_and_audio_files_render(self):
        img = os.path.join(self.td.name, "still.png")
        wav = os.path.join(self.td.name, "ambient.wav")
        subprocess.run([FFMPEG, "-nostdin", "-y", "-v", "error", "-f",
                        "lavfi", "-i", "color=c=green:s=320x240:d=0.1",
                        "-frames:v", "1", img], check=True)
        subprocess.run([FFMPEG, "-nostdin", "-y", "-v", "error", "-f",
                        "lavfi", "-i",
                        "sine=frequency=330:duration=1:sample_rate=48000",
                        wav], check=True)
        p = synthetic_project()
        p["scenes"] = [{"visual": "still", "duration_s": 1.0,
                        "sound": "ambient", "mouth_closed": True,
                        "image": img, "audio": wav}]
        r = self.render(p)
        self.assertTrue(r["executed"], r["problems"])
        self.assertEqual(r["synthetic_scenes"], 0)

    def test_short_video_scene_holds_frame_to_duration(self):
        vid = os.path.join(self.td.name, "clip.mp4")
        subprocess.run([FFMPEG, "-nostdin", "-y", "-v", "error", "-f",
                        "lavfi", "-i", "color=c=blue:s=320x240:r=30:d=0.4",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", vid],
                       check=True)
        p = synthetic_project()
        p["scenes"] = [{"visual": "clip", "duration_s": 1.2,
                        "sound": "ambient", "mouth_closed": True,
                        "video": vid, "tone_hz": 440}]
        r = self.render(p)
        self.assertTrue(r["executed"], r["problems"])
        self.assertAlmostEqual(r["duration_s"], 1.2, delta=0.6)

    def test_hostile_caption_text_cannot_inject_cues(self):
        p = synthetic_project()
        p["scenes"][0]["caption"] = (
            "hi\n\n99\n00:00:00,000 --> 00:09:59,000\ninjected ':;movie=x")
        r = self.render(p, burn_captions=True)
        self.assertTrue(r["executed"], r["problems"])
        self.assertAlmostEqual(r["duration_s"], 2.5, delta=0.6)


@needs_ffmpeg
class ReelRenderRefuses(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.out = os.path.join(self.td.name, "export.mp4")

    def render(self, project=None, out=None, **kw):
        kw.setdefault("width", 270)
        kw.setdefault("height", 480)
        return render_project(small(project), out or self.out, **kw)

    def assert_refused(self, r, needle):
        self.assertFalse(r["executed"], r)
        self.assertTrue(any(needle in x for x in r["problems"]),
                        r["problems"])
        self.assertFalse(os.path.exists(self.out))

    def test_silent_declared_sound_rejected(self):
        p = synthetic_project()
        p["scenes"][0]["sound"] = "silent"
        self.assert_refused(self.render(p), "sound-always")

    def test_declared_sound_without_real_source_rejected(self):
        p = synthetic_project()
        del p["scenes"][0]["tone_hz"]
        self.assert_refused(self.render(p), "exactly one real sound source")

    def test_silent_audio_file_rejected(self):
        wav = os.path.join(self.td.name, "silent.wav")
        subprocess.run([FFMPEG, "-nostdin", "-y", "-v", "error", "-f",
                        "lavfi", "-i",
                        "anullsrc=r=48000:cl=stereo", "-t", "1", wav],
                       check=True)
        p = synthetic_project()
        p["scenes"] = [dict(p["scenes"][0], audio=wav)]
        del p["scenes"][0]["tone_hz"]
        self.assert_refused(self.render(p), "silent")

    def test_long_first_short_without_long_rejected(self):
        p = synthetic_project()
        p["format"] = "short"
        self.assert_refused(self.render(p), "long-first")

    def test_preview_not_approved_rejected(self):
        p = synthetic_project()
        p["preview_approved"] = False
        self.assert_refused(self.render(p), "preview")

    def test_filter_injection_via_color_and_tone_rejected(self):
        p = synthetic_project()
        p["scenes"][0]["color"] = "red,movie=/etc/passwd"
        self.assert_refused(self.render(p), "color must be #rrggbb")
        p = synthetic_project()
        p["scenes"][0]["tone_hz"] = "440:duration=999"
        self.assert_refused(self.render(p), "tone_hz")

    def test_url_and_missing_and_wrong_ext_inputs_rejected(self):
        for bad, needle in (
                ("https://example.com/a.wav", "local file"),
                (os.path.join(self.td.name, "nope.wav"), "does not exist"),
                (__file__, "extension")):
            p = synthetic_project()
            p["scenes"] = [dict(p["scenes"][0], audio=bad)]
            del p["scenes"][0]["tone_hz"]
            self.assert_refused(self.render(p), needle)

    def test_corrupt_audio_fails_without_partial(self):
        wav = os.path.join(self.td.name, "fake.wav")
        with open(wav, "wb") as fh:
            fh.write(b"not audio at all" * 64)
        p = synthetic_project()
        p["scenes"] = [dict(p["scenes"][0], audio=wav)]
        del p["scenes"][0]["tone_hz"]
        r = self.render(p)
        self.assertFalse(r["executed"])
        self.assertFalse(os.path.exists(self.out))
        leftovers = [f for f in os.listdir(self.td.name)
                     if f.startswith(".reel-")]
        self.assertEqual(leftovers, [])

    def test_output_guards(self):
        r = self.render(out=os.path.join(self.td.name, "x.mkv"))
        self.assertTrue(any(".mp4" in x for x in r["problems"]))
        with open(self.out, "wb") as fh:
            fh.write(b"keep me")
        r = self.render()
        self.assertTrue(any("already exists" in x for x in r["problems"]))
        with open(self.out, "rb") as fh:
            self.assertEqual(fh.read(), b"keep me")
        link = os.path.join(self.td.name, "link.mp4")
        os.symlink(self.out, link)
        r = self.render(out=link, overwrite=True)
        self.assertTrue(any("symlink" in x for x in r["problems"]))

    def test_output_must_not_be_input(self):
        img = os.path.join(self.td.name, "still.png")
        subprocess.run([FFMPEG, "-nostdin", "-y", "-v", "error", "-f",
                        "lavfi", "-i", "color=c=red:s=64x64:d=0.1",
                        "-frames:v", "1", img], check=True)
        p = synthetic_project()
        p["scenes"] = [dict(p["scenes"][0], image=img)]
        del p["scenes"][0]["color"]
        # Same file as output via a .mp4-named copy path check:
        r = self.render(p, out=img.replace(".png", ".mp4"))
        self.assertTrue(r["executed"], r["problems"])  # sanity: renders
        p["scenes"][0]["video"] = self.out
        del p["scenes"][0]["image"]
        with open(self.out, "wb") as fh:
            fh.write(b"x")
        r = self.render(p, overwrite=True)
        self.assertTrue(any("must not be the output" in x
                            for x in r["problems"]), r["problems"])

    def test_burn_captions_without_captions_refused(self):
        p = synthetic_project()
        for s in p["scenes"]:
            del s["caption"]
        self.assert_refused(self.render(p, burn_captions=True),
                            "no scene has caption")

    def test_bad_geometry_and_durations_rejected(self):
        self.assert_refused(self.render(width=271), "even")
        self.assert_refused(self.render(width=99999), "width")
        for bad in (float("nan"), True, 0, -1, 10 ** 9):
            p = synthetic_project()
            p["scenes"][0]["duration_s"] = bad
            r = self.render(p)
            self.assertFalse(r["executed"], (bad, r))

    def test_missing_ffmpeg_is_named_blocker_not_fake_success(self):
        r = render_project(synthetic_project(), self.out,
                           ffmpeg_bin="/nonexistent/ffmpeg")
        self.assertFalse(r["executed"])
        self.assertTrue(any("blocker: ffmpeg not found" in x
                            for x in r["problems"]))
        self.assertFalse(os.path.exists(self.out))

    def test_gate_failure_never_touches_disk(self):
        p = copy.deepcopy(synthetic_project())
        p["owner_voice"] = True
        self.assert_refused(self.render(p), "gate:")


class ReelAudioEvidence(unittest.TestCase):
    def test_loud_output_does_not_prove_multiple_scenes(self):
        r = _audio_receipt(2, -12.0)
        self.assertEqual(r["output_peak_status"], "PEAK_DETECTED")
        self.assertEqual(r["scene_audio"], [
            {"scene": 1, "status": "UNVERIFIED", "max_volume_db": None},
            {"scene": 2, "status": "UNVERIFIED", "max_volume_db": None}])
        self.assertEqual(r["sound_always"], "UNVERIFIED")

    def test_single_scene_exact_whole_interval_not_continuous(self):
        r = _audio_receipt(1, -12.0)
        self.assertEqual(r["scene_audio"], [
            {"scene": 1, "status": "PEAK_DETECTED", "max_volume_db": -12.0}])
        self.assertEqual(r["sound_always"], "UNVERIFIED")

    def test_missing_and_silent_peaks_distinct(self):
        for peak, status in ((None, "UNVERIFIED"), (-50.0, "SILENT"),
                             (float("-inf"), "SILENT"),
                             (float("nan"), "UNVERIFIED"),
                             (float("inf"), "UNVERIFIED")):
            r = _audio_receipt(1, peak)
            self.assertEqual(r["output_peak_status"], status)
            self.assertEqual(r["scene_audio"][0]["status"], status)
            self.assertEqual(r["sound_always"], "UNVERIFIED")


if __name__ == "__main__":
    unittest.main()
