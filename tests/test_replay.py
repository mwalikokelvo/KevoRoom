import unittest

from kevoroom import replay
from kevoroom.core import Room
from kevoroom.prompting import GATE_TEMPLATE as GATE
from kevoroom.server import TOOLS, dispatch


class ReplayTest(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        self.owner_reg = self.room.register_agent("owner", "owner")
        self.owner = self.room.auth(self.owner_reg["token"])
        self.bot = self.room.register_agent("codex", "builder",
                                            ["read", "post", "claim"])
        self.codex = self.room.auth(self.bot["token"])
        self.other = self.room.register_agent("dot", "builder", ["read"])
        self.dot = self.room.auth(self.other["token"])
        rid = replay.start_recording(self.room, self.codex, "run 1")["recording_id"]
        self.rid = rid
        rec = lambda *a, **k: replay.record_event(self.room, self.codex, rid, *a, **k)
        rec("agent/codex", "working", "started", wall_ms=1000)          # 1
        rec("task/t1", "queued", "Build slice", wall_ms=1100)            # 2
        rec("task/t1", "working", "claimed", wall_ms=2000)               # 3
        rec("tool/gh", "working", "pr create", wall_ms=2100)             # 4
        rec("approval/a1", "waiting", "merge?", wall_ms=3000)            # 5
        rec("tool/gh", "failed", "CI billing blocked", wall_ms=3100)     # 6
        rec("task/t1", "blocked", "waiting on CI", wall_ms=3200)         # 7
        rec("approval/a1", "approved", "user tapped", wall_ms=9000)      # 8

    def test_entity_paths_and_states_validated(self):
        for bad in ("codex", "room/x", "agent/", "agent/a b", "agent//x"):
            with self.assertRaises(ValueError):
                replay.record_event(self.room, self.codex, self.rid, bad, "working")
        with self.assertRaises(ValueError):
            replay.record_event(self.room, self.codex, self.rid,
                                "agent/codex", "sleeping")
        ok = replay.record_event(self.room, self.codex, self.rid,
                                 "tool/gh/pr/checks", "working", wall_ms=9500)
        self.assertEqual(ok["seq"], 9)

    def test_secret_like_text_refused(self):
        with self.assertRaises(ValueError):
            replay.record_event(self.room, self.codex, self.rid, "tool/gh",
                                "working", label="token=abcdefgh12345678")

    def test_lanes_segments_and_current_state(self):
        v = replay.view(self.room, self.owner, self.rid)
        lanes = {l["entity_path"]: l for l in v["lanes"]}
        self.assertEqual(list(lanes), ["agent/codex", "task/t1",
                                       "tool/gh", "approval/a1"])
        seg = lanes["task/t1"]["segments"]
        self.assertEqual([s["state"] for s in seg],
                         ["queued", "working", "blocked"])
        self.assertEqual((seg[0]["from_seq"], seg[0]["to_seq"]), (2, 3))
        self.assertIsNone(seg[-1]["to_seq"])
        self.assertEqual(lanes["approval/a1"]["current_state"], "approved")
        self.assertEqual(v["bounds"], {"seq": [1, 8], "wall": [1000, 9000]})
        self.assertTrue(v["local_only"])

    def test_latest_at_on_both_timelines(self):
        by_seq = replay.view(self.room, self.owner, self.rid, at=5)
        ent = by_seq["latest_at"]["entities"]
        self.assertEqual(ent["task/t1"]["state"], "working")
        self.assertEqual(ent["approval/a1"]["state"], "waiting")
        by_wall = replay.view(self.room, self.owner, self.rid,
                              timeline="wall", at=2500)
        ent = by_wall["latest_at"]["entities"]
        self.assertEqual(ent["tool/gh"]["state"], "working")
        self.assertNotIn("approval/a1", ent)

    def test_range_and_prefix_and_kinds(self):
        v = replay.view(self.room, self.owner, self.rid, start=3, end=6)
        self.assertEqual([e["seq"] for e in v["events"]], [3, 4, 5, 6])
        v = replay.view(self.room, self.owner, self.rid,
                        timeline="wall", start=3000, end=3200)
        self.assertEqual([e["seq"] for e in v["events"]], [5, 6, 7])
        v = replay.view(self.room, self.owner, self.rid, prefix="task")
        self.assertEqual([l["entity_path"] for l in v["lanes"]], ["task/t1"])
        v = replay.view(self.room, self.owner, self.rid,
                        kinds=["approval", "tool"])
        self.assertEqual({l["kind"] for l in v["lanes"]}, {"approval", "tool"})
        with self.assertRaises(ValueError):
            replay.view(self.room, self.owner, self.rid, timeline="vibes")

    def test_reviewer_layer_append_only(self):
        replay.seal_recording(self.room, self.codex, self.rid)
        with self.assertRaises(ValueError):
            replay.record_event(self.room, self.codex, self.rid,
                                "agent/codex", "done")
        note = replay.add_note(self.room, self.owner, self.rid, 6, "flag",
                               "CI billing, not code")
        self.assertEqual(note["verdict"], "flag")
        v = replay.view(self.room, self.owner, self.rid)
        self.assertEqual(v["notes"][0]["author"], "owner")
        self.assertEqual(len(v["events"]), 8)  # events untouched
        with self.assertRaises(ValueError):
            replay.add_note(self.room, self.owner, self.rid, 99, "note", "x")
        with self.assertRaises(ValueError):
            replay.add_note(self.room, self.owner, self.rid, 6, "shrug", "x")

    def test_blueprint_shareable_and_content_free(self):
        bp = replay.blueprint(self.room, self.owner, self.rid)
        self.assertEqual(bp["kind"], "kevoroom-replay-blueprint")
        blob = str(bp)
        for leak in ("codex", "t1", "merge?", "CI billing", "run 1"):
            self.assertNotIn(leak, blob)
        applied = replay.apply_blueprint(self.room, self.owner, self.rid, bp)
        self.assertEqual(len(applied["lanes"]), 4)
        smuggled = dict(bp, events=[{"label": "x"}])
        with self.assertRaises(ValueError):
            replay.validate_blueprint(smuggled)
        smuggled_lane = dict(bp, lanes=[{"kind": "task", "depth": 1,
                                         "entity_path": "task/t1"}])
        with self.assertRaises(ValueError):
            replay.validate_blueprint(smuggled_lane)

    def test_incident_preset_windows_first_trouble(self):
        out = replay.incident_view(self.room, self.owner, self.rid)
        self.assertEqual(out["incident_seq"], 6)
        self.assertEqual(out["blueprint"]["preset"], "incident")
        seqs = [e["seq"] for e in out["view"]["events"]]
        self.assertIn(6, seqs)
        self.assertNotIn(1, seqs)  # agent lane + far past both out
        self.assertEqual(
            out["view"]["latest_at"]["entities"]["tool/gh"]["state"], "failed")

    def test_recording_local_only_no_export(self):
        with self.assertRaises(PermissionError):
            replay.export_recording(self.room, self.owner, self.rid)
        listed = replay.list_recordings(self.room, self.owner)
        self.assertTrue(listed[0]["local_only"])

    def test_access_scoped_to_creator_and_owner(self):
        with self.assertRaises(PermissionError):
            replay.view(self.room, self.dot, self.rid)
        self.assertEqual(replay.list_recordings(self.room, self.dot), [])
        self.assertEqual(len(replay.list_recordings(self.room, self.codex)), 1)

    def test_capture_from_room_state_excludes_e2ee(self):
        self.room.create_room(self.owner, "ops")
        self.room.add_member(self.owner, "ops", self.bot["agent_id"])
        self.room.create_task(self.codex, "ops", "Visible task", "KevoRoom",
                              gate=GATE)
        self.room.create_room(self.owner, "vault", "private", True)
        self.room.db.execute(
            "INSERT INTO tasks(id,room_id,title,status,created,updated) "
            "SELECT 'secret-task', id, 'E2EE task', 'Queued', 1, 1 "
            "FROM rooms WHERE name='vault'")
        self.room.db.commit()
        self.room.request_decision(self.codex, "ops", "Ship it?", "Yes")
        out = dispatch(self.room, self.owner_reg["token"], "replay_capture", {})
        v = replay.view(self.room, self.owner, out["recording_id"])
        labels = [e["label"] for e in v["events"]]
        self.assertIn("Visible task", labels)
        self.assertIn("Ship it?", labels)
        self.assertNotIn("E2EE task", labels)
        kinds = {l["kind"] for l in v["lanes"]}
        self.assertEqual(kinds, {"agent", "task", "approval"})
        with self.assertRaises(PermissionError):
            replay.capture(self.room, self.codex)

    def test_dispatch_round_trip(self):
        out = dispatch(self.room, self.bot["token"], "replay_view",
                       {"recording_id": self.rid, "at": 4})
        self.assertEqual(out["latest_at"]["entities"]["tool/gh"]["state"],
                         "working")
        for tool in ("replay_start", "replay_record", "replay_view",
                     "replay_note", "replay_blueprint", "replay_incident",
                     "replay_capture"):
            self.assertIn(tool, TOOLS)
        bp = dispatch(self.room, self.owner_reg["token"], "replay_blueprint",
                      {"preset": "incident"})
        self.assertEqual(bp["preset"], "incident")


if __name__ == "__main__":
    unittest.main()
