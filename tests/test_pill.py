import pathlib
import unittest

from kevoroom.pill import PillBoard, classify_action

STATIC = pathlib.Path(__file__).resolve().parents[1] / "kevoroom" / "static"


class PillStates(unittest.TestCase):
    def test_idle_talk_or_type_not_recording(self):
        snap = PillBoard().snapshot()
        self.assertEqual(snap["state"], "idle")
        self.assertEqual(snap["pill"], "Talk or type")
        self.assertFalse(snap["recording"])
        self.assertTrue(snap["typed_fallback"] and snap["kill_switch"])

    def test_always_listen_needs_consent(self):
        p = PillBoard()
        with self.assertRaises(ValueError):
            p.listen("always")
        self.assertEqual(p.listen("always", consent=True)["state"], "listening")
        self.assertTrue(p.snapshot()["recording"])
        self.assertEqual(p.stop_listening()["state"], "idle")

    def test_safe_command_safety_check_then_acting(self):
        p = PillBoard(); p.listen()
        snap = p.submit("play music")
        self.assertEqual(snap["state"], "safety-check")
        self.assertIn("Checking for safety", snap["pill"])
        snap = p.safety_check()
        self.assertEqual(snap["state"], "acting")
        self.assertEqual(snap["lanes"][0]["status"], "running")

    def test_approval_class_parks_in_confirm(self):
        for title in ("send the email", "delete the draft",
                       "release the build", "buy tickets"):
            p = PillBoard(); p.submit(title); snap = p.safety_check()
            self.assertEqual(snap["state"], "confirm", title)
            self.assertIn("Needs your approval", snap["pill"])
        p = PillBoard(); p.submit("send the email"); p.safety_check()
        self.assertEqual(p.confirm(False)["state"], "idle")
        p.submit("send the email"); p.safety_check()
        with self.assertRaises(ValueError):
            p.confirm("yes")  # truthy is not approval
        self.assertEqual(p.confirm(True)["state"], "acting")

    def test_parallel_lanes_and_barge_in(self):
        p = PillBoard()
        p.submit("build the app"); p.safety_check()   # background lane
        p.submit("play music"); snap = p.safety_check()
        self.assertIn("Still building", snap["pill"])
        self.assertIn("play music", snap["pill"])
        p.submit("read the news"); p.safety_check()   # barge-in
        lanes = {l["title"]: l["status"] for l in p.snapshot()["lanes"]}
        self.assertEqual(lanes["play music"], "stopped")
        self.assertEqual(lanes["build the app"], "running")
        self.assertEqual(lanes["read the news"], "running")

    def test_kill_switch_stops_everything_and_resets_consent(self):
        p = PillBoard(); p.listen("always", consent=True)
        p.submit("build the app"); p.safety_check()
        p.submit("send the email"); p.safety_check()
        snap = p.kill()
        self.assertEqual(snap["state"], "idle")
        self.assertEqual(snap["mode"], "push_to_talk")
        self.assertFalse(snap["consent"] or snap["recording"])
        self.assertTrue(all(l["status"] == "stopped" for l in snap["lanes"]))
        self.assertEqual(len(snap["stopped"]), 2)

    def test_secret_like_and_bad_flow_refused(self):
        p = PillBoard()
        with self.assertRaises(ValueError):
            p.submit("my api key is hunter2")
        with self.assertRaises(ValueError):
            p.safety_check()
        p.submit("send the email"); p.safety_check()
        with self.assertRaises(ValueError):
            p.submit("play music")  # confirm first, or stop
        self.assertEqual(classify_action("play music"), "read")

    def test_ui_wiring_present(self):
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        for text in ('id="pill"', 'data-state="idle"', 'id="pill-talk"',
                     'id="pill-input"', 'id="pill-confirm"', 'id="pill-kill"',
                     'id="pill-lanes"'):
            self.assertIn(text, html)
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        for text in ("pill_snapshot", "pill_listen", "pill_submit",
                     "pill_safety_check", "pill_confirm", "pill_kill",
                     "renderPill", "SpeechRecognition"):
            self.assertIn(text, app)
        self.assertNotIn("innerHTML", app)
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        for state in ("idle", "listening", "safety-check", "acting", "confirm"):
            self.assertIn(f'#pill[data-state="{state}"]', css)


class PillRoomApi(unittest.TestCase):
    def test_owner_only_dispatch_flow(self):
        from kevoroom.core import Room
        from kevoroom.server import dispatch
        room = Room(":memory:")
        owner = room.register_agent("Owner", "owner")
        snap = dispatch(room, owner["token"], "pill_snapshot", {})
        self.assertEqual(snap["state"], "idle")
        dispatch(room, owner["token"], "pill_submit",
                 {"title": "build the app"})
        snap = dispatch(room, owner["token"], "pill_safety_check", {})
        self.assertEqual(snap["state"], "acting")
        snap = dispatch(room, owner["token"], "pill_kill", {})
        self.assertEqual(snap["state"], "idle")
        guest = room.register_agent("guest", "agent")
        with self.assertRaises(PermissionError):
            dispatch(room, guest["token"], "pill_snapshot", {})


if __name__ == "__main__":
    unittest.main()
