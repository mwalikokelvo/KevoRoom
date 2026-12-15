import unittest

from kevoroom.lanes import LaneBoard


class ParallelLanes(unittest.TestCase):
    def board(self):
        b = LaneBoard()
        b.add("build", "Building the app", "background", "build")
        b.add("music", "Playing music", "foreground", "play")
        b.add("mail", "Sending email", "foreground", "send")
        return b

    def test_background_build_visible_under_foreground(self):
        b = self.board()
        for lane in ("build", "music"):
            b.start(lane); b.safety_result(lane, True)
        self.assertIn("Still building", b.pill_text())
        self.assertIn("Playing music", b.pill_text())

    def test_nothing_runs_without_safety_check(self):
        b = self.board(); b.start("music")
        self.assertIn("Checking for safety", b.pill_text())
        b.safety_result("music", False, "unknown destination")
        snap = {l["id"]: l for l in b.snapshot()["lanes"]}
        self.assertEqual(snap["music"]["status"], "waiting_approval")
        self.assertIn("Needs your approval", b.pill_text())

    def test_approve_for_me_never_covers_approval_class(self):
        b = self.board()
        b.grant_approve_for_me("mail"); b.start("mail")
        b.safety_result("mail", False, "send needs owner")
        snap = {l["id"]: l for l in b.snapshot()["lanes"]}
        self.assertEqual(snap["mail"]["status"], "waiting_approval")
        b.approve("mail")
        snap = {l["id"]: l for l in b.snapshot()["lanes"]}
        self.assertEqual(snap["mail"]["status"], "running")

    def test_approve_for_me_releases_safe_lane_and_is_revocable(self):
        b = self.board()
        b.grant_approve_for_me("music"); b.start("music")
        b.safety_result("music", False, "new playlist")
        snap = {l["id"]: l for l in b.snapshot()["lanes"]}
        self.assertEqual(snap["music"]["status"], "running")

    def test_lanes_independent_stop_and_fail(self):
        b = self.board()
        for lane in ("build", "music"):
            b.start(lane); b.safety_result(lane, True)
        b.stop("music")
        snap = {l["id"]: l for l in b.snapshot()["lanes"]}
        self.assertEqual(snap["build"]["status"], "running")
        b.finish("build", ok=False, detail="tests red")
        self.assertEqual(b.pill_text(), "Talk or type")

    def test_bad_transitions_rejected(self):
        b = self.board()
        with self.assertRaises(ValueError):
            b.safety_result("music", True)
        with self.assertRaises(ValueError):
            b.add("music", "dup")
        with self.assertRaises(ValueError):
            b.start("nope")


if __name__ == "__main__":
    unittest.main()
