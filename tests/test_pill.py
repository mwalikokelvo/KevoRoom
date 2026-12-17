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
        p = PillBoard(); p.set_action_mode("background"); p.listen()
        snap = p.submit("play music")
        self.assertEqual(snap["state"], "safety-check")
        self.assertIn("Checking for safety", snap["pill"])
        snap = p.safety_check()
        self.assertEqual(snap["state"], "acting")
        self.assertEqual(snap["lanes"][0]["status"], "running")

    def test_approval_class_parks_in_confirm(self):
        for title in ("send the email", "delete the draft",
                       "release the build", "buy tickets"):
            p = PillBoard(); p.set_action_mode("background"); p.submit(title); snap = p.safety_check()
            self.assertEqual(snap["state"], "confirm", title)
            self.assertIn("Needs your approval", snap["pill"])
        p = PillBoard(); p.set_action_mode("background"); p.submit("send the email"); p.safety_check()
        self.assertEqual(p.confirm(False)["state"], "idle")
        p.submit("send the email"); p.safety_check()
        with self.assertRaises(ValueError):
            p.confirm("yes")  # truthy is not approval
        self.assertEqual(p.confirm(True)["state"], "acting")

    def test_parallel_lanes_and_barge_in(self):
        p = PillBoard(); p.set_action_mode("background")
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
        p = PillBoard(); p.set_action_mode("background"); p.listen("always", consent=True)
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
        p.set_action_mode("background"); p.submit("send the email"); p.safety_check()
        with self.assertRaises(ValueError):
            p.submit("play music")  # confirm first, or stop
        self.assertEqual(classify_action("play music"), "read")

    def test_no_downgrade_or_default_approval(self):
        p = PillBoard()
        p.set_action_mode("background"); p.submit("send the email", action="read", kind="background")
        snap = p.safety_check()
        self.assertEqual(snap["state"], "confirm")
        self.assertEqual(snap["lanes"][0]["kind"], "foreground")
        with self.assertRaises(ValueError):
            p.confirm()  # omitted approval is not approval
        with self.assertRaises(ValueError):
            PillBoard().submit("play music", action=["send"])
        q = PillBoard(); q.set_action_mode("background"); q.submit("play music"); q.safety_check()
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
        p = PillBoard(); p.set_action_mode("background"); p.submit("play music"); p.safety_check()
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
        p = PillBoard(); p.set_action_mode("background"); p.submit("delete the test files"); p.safety_check()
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
        for state in ("idle", "listening", "safety-check", "acting", "confirm", "planned"):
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
        self.assertEqual(snap["state"], "planned")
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
        # dry-run default: plans the send, acts on nothing, no confirm
        self.assertEqual(snap["state"], "planned")
        self.assertEqual(snap["action_mode"], "dry-run")
        self.assertFalse(snap["acts"] or snap["pointer_moves"])


if __name__ == "__main__":
    unittest.main()


class ActionModes(unittest.TestCase):
    def test_dry_run_and_guide_never_act(self):
        for mode in ("dry-run", "guide"):
            p = PillBoard(); p.set_action_mode(mode)
            p.submit("send the email"); snap = p.safety_check()
            self.assertEqual(snap["state"], "planned", mode)
            self.assertEqual(snap["lanes"][0]["status"], "planned", mode)
            self.assertFalse(snap["acts"] or snap["pointer_moves"], mode)
            self.assertIn("acts on nothing", snap["mode_detail"])
        self.assertEqual(PillBoard().snapshot()["action_mode"], "dry-run")

    def test_drive_needs_explicit_enable_and_takeover(self):
        p = PillBoard()
        with self.assertRaises(ValueError):
            p.set_action_mode("drive")
        p.set_action_mode("drive", allow_drive=True)
        self.assertTrue(p.snapshot()["pointer_moves"])
        p.submit("build the app"); p.safety_check()   # background
        p.submit("play music"); p.safety_check()      # foreground
        snap = p.user_takeover()
        lanes = {l["title"]: l["status"] for l in snap["lanes"]}
        self.assertEqual(lanes["play music"], "stopped")
        self.assertEqual(lanes["build the app"], "running")

    def test_background_takeover_is_noop_pointer_stays(self):
        p = PillBoard(); p.set_action_mode("background")
        p.submit("play music"); p.safety_check()
        snap = p.user_takeover()
        self.assertEqual(snap["stopped"], [])
        self.assertFalse(snap["pointer_moves"])
        self.assertEqual(snap["lanes"][0]["status"], "running")

    def test_confirm_countdown_expiry_never_approves(self):
        clock = [100.0]
        p = PillBoard(now=lambda: clock[0]); p.set_action_mode("background")
        p.submit("send the email"); snap = p.safety_check()
        self.assertEqual(snap["confirm_countdown_s"], 30)
        clock[0] += 31
        with self.assertRaises(ValueError):
            p.confirm(True)
        snap = p.snapshot()
        self.assertEqual(snap["state"], "idle")
        self.assertEqual(snap["lanes"][0]["status"], "stopped")

    def test_step_timings(self):
        clock = [0.0]
        p = PillBoard(now=lambda: clock[0])
        p.submit("search the directory", steps=["open search", "press go"])
        p.safety_check(); p.start_step(0); clock[0] += 1.25
        snap = p.finish_step(0, True)
        self.assertEqual(snap["steps"][0]["duration_s"], 1.25)
        self.assertEqual(snap["steps"][0]["status"], "done")
        with self.assertRaises(ValueError):
            p.finish_step(1, True)
        with self.assertRaises(ValueError):
            PillBoard().submit("play music", steps=["x"] * 21)


class ReviewBlockers(unittest.TestCase):
    def test_mode_switch_mid_flight_refused(self):
        p = PillBoard(); p.submit("send the email"); p.safety_check()
        with self.assertRaises(ValueError):
            p.set_action_mode("background")
        q = PillBoard(); q.set_action_mode("background")
        q.submit("send the email"); q.safety_check()
        with self.assertRaises(ValueError):
            q.set_action_mode("dry-run")

    def test_kill_resets_drive_and_steps(self):
        p = PillBoard(); p.set_action_mode("drive", allow_drive=True)
        p.submit("play music", steps=["open"]); p.safety_check(); p.kill()
        snap = p.snapshot()
        self.assertEqual((snap["action_mode"], snap["steps"]), ("dry-run", []))
        self.assertFalse(snap["pointer_moves"])

    def test_steps_validated_before_mutation_and_screened(self):
        p = PillBoard(); p.set_action_mode("background")
        p.submit("play music"); p.safety_check()
        for bad in (["x"] * 21, "abc", 123, ["api key hunter2"], ["y" * 121]):
            with self.assertRaises(ValueError):
                p.submit("read the news", steps=bad)
        self.assertEqual(p.snapshot()["lanes"][0]["status"], "running")

    def test_takeover_during_confirm_stops(self):
        p = PillBoard(); p.set_action_mode("drive", allow_drive=True)
        p.submit("send the email"); p.safety_check()
        snap = p.user_takeover()
        self.assertEqual(snap["lanes"][0]["status"], "stopped")
        self.assertEqual(snap["state"], "idle")

    def test_room_dispatch_modes_steps_tick(self):
        from kevoroom.core import Room
        from kevoroom.server import dispatch
        room = Room(":memory:"); owner = room.register_agent("Owner", "owner")
        t = owner["token"]
        dispatch(room, t, "pill_set_action_mode", {"mode": "background"})
        dispatch(room, t, "pill_submit",
                 {"title": "send the email", "steps": ["open", "send"]})
        snap = dispatch(room, t, "pill_safety_check", {})
        self.assertEqual(snap["state"], "confirm")
        self.assertIsNotNone(snap["confirm_countdown_s"])
        dispatch(room, t, "pill_confirm", {"approve": True})
        dispatch(room, t, "pill_start_step", {"index": 0})
        snap = dispatch(room, t, "pill_finish_step", {"index": 0, "ok": True})
        self.assertEqual(snap["steps"][0]["status"], "done")
        snap = dispatch(room, t, "pill_tick", {})
        self.assertEqual(snap["state"], "acting")


class ReReviewBlockers(unittest.TestCase):
    def test_approval_class_step_parks_in_confirm(self):
        p = PillBoard(); p.set_action_mode("drive", allow_drive=True)
        p.submit("play music", steps=["send the email"])
        snap = p.safety_check()
        self.assertEqual(snap["state"], "confirm")
        with self.assertRaises(ValueError):
            p.start_step(0)

    def test_planned_background_lane_finishable_then_switch(self):
        p = PillBoard(); p.submit("build the app"); snap = p.safety_check()
        self.assertEqual(snap["lanes"][0]["status"], "planned")
        p.finish_lane(snap["lanes"][0]["id"], True)
        self.assertEqual(p.set_action_mode("background")["action_mode"],
                         "background")


class StepOwnership(unittest.TestCase):
    def _board_with_bg(self):
        p = PillBoard(); p.set_action_mode("background")
        p.submit("build the app"); p.safety_check()
        p.submit("play music", steps=["send the email"]); p.safety_check()
        return p

    def test_rejected_step_cannot_start_beside_background(self):
        p = self._board_with_bg(); p.confirm(False)
        self.assertEqual(p.snapshot()["state"], "acting")  # build lane
        with self.assertRaises(ValueError):
            p.start_step(0)

    def test_expired_step_cannot_start_beside_background(self):
        clock = [0.0]
        p = PillBoard(now=lambda: clock[0]); p.set_action_mode("background")
        p.submit("build the app"); p.safety_check()
        p.submit("play music", steps=["send the email"]); p.safety_check()
        clock[0] += 31; p.tick()
        with self.assertRaises(ValueError):
            p.start_step(0)
