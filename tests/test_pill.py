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

    def test_no_downgrade_or_default_approval(self):
        p = PillBoard()
        p.submit("send the email", action="read", kind="background")
        snap = p.safety_check()
        self.assertEqual(snap["state"], "confirm")
        self.assertEqual(snap["lanes"][0]["kind"], "foreground")
        with self.assertRaises(ValueError):
            p.confirm()  # omitted approval is not approval
        with self.assertRaises(ValueError):
            PillBoard().submit("play music", action=["send"])
        q = PillBoard(); q.submit("play music"); q.safety_check()
        with self.assertRaises(ValueError):
            q.submit("read the news", kind="bogus")
        self.assertEqual(q.snapshot()["lanes"][0]["status"], "running")

    def test_classifier_inflections_and_nouns(self):
        for title in ("sending the email", "text her back", "paid the bill",
                      "transfer the money", "wipe the drive",
                      "ship it", "push to main", "spending the budget",
                      "deleting the file", "publishing the post"):
            self.assertNotEqual(classify_action(title), "read", title)
        for title in ("read the draft and send it", "build the app and text her",
                      "email her", "message her", "wiping the drive",
                      "trashing the files", "wiring the money"):
            self.assertNotEqual(classify_action(title), "read", title)
        for title in ("read the email", "play music", "build the app",
                      "check my payment", "show deleted files",
                      "list releases", "build the release notes",
                      "read the order confirmation"):
            self.assertEqual(classify_action(title), "read", title)

    def test_listen_while_acting_barge_in_and_consent_reset(self):
        p = PillBoard(); p.submit("play music"); p.safety_check()
        p.listen("always", consent=True)
        p.submit("read the news"); p.safety_check()
        lanes = {l["title"]: l["status"] for l in p.snapshot()["lanes"]}
        self.assertEqual(lanes["play music"], "stopped")
        snap = p.kill()
        self.assertEqual((snap["mode"], snap["consent"]),
                         ("push_to_talk", False))
        p.listen("always", consent=True); p.stop_listening()
        self.assertFalse(p.snapshot()["consent"])

    def test_bare_secret_refused_not_stored(self):
        for title in ("my pin is 1234", "code is 123456",
                      "1234 is my pin", "pin1234"):
            p = PillBoard()
            with self.assertRaises(ValueError):
                p.submit(title)
            self.assertEqual(p.snapshot()["lanes"], [])

    def test_background_only_leading_verb(self):
        p = PillBoard(); p.submit("delete the test files"); p.safety_check()
        snap = p.confirm(True)
        self.assertEqual(snap["lanes"][0]["kind"], "foreground")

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
        for method, args in (("pill_snapshot", {}),
                             ("pill_submit", {"title": "play music"}),
                             ("pill_confirm", {"approve": True}),
                             ("pill_kill", {})):
            with self.assertRaises(PermissionError):
                dispatch(room, guest["token"], method, args)
        dispatch(room, owner["token"], "pill_submit",
                 {"title": "send the email", "action": "read"})
        snap = dispatch(room, owner["token"], "pill_safety_check", {})
        self.assertEqual(snap["state"], "confirm")
        with self.assertRaises(ValueError):
            dispatch(room, owner["token"], "pill_confirm", {})


if __name__ == "__main__":
    unittest.main()
