"""Actual presence API: no hidden-room or conversation activity inference."""
import time
import unittest

from kevoroom import Room
from kevoroom.prompting import GATE_TEMPLATE as GATE
from kevoroom.server import dispatch


class PresenceActivityTest(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        self.owner, self.owner_reg = self.agent("owner", "owner")
        self.worker, self.worker_reg = self.agent("worker")
        self.participant, self.participant_reg = self.agent("participant")
        self.member, self.member_reg = self.agent("room member")
        self.outsider, self.outsider_reg = self.agent("outsider")
        self.room_id = self.r.create_room(self.owner, "ops")["room_id"]
        for a in (self.worker, self.participant, self.member):
            self.r.add_member(self.owner, "ops", a["id"])

    def agent(self, name, role="builder"):
        reg = self.r.register_agent(name, role, ["read", "post", "claim"])
        return self.r.auth(reg["token"]), reg

    def presence(self, viewer, target=None):
        target = target or self.worker
        return next(p for p in self.r.presence(viewer) if p["id"] == target["id"])

    def state(self, viewer, target=None):
        return self.presence(viewer, target)["activity"]

    def create_run(self, status="working", task_id=None, decision_id=None):
        c = self.r.create_conversation(
            self.worker, "ops", "Synthetic private conversation",
            task_id=task_id, decision_id=decision_id,
            participant_ids=[self.participant["id"]])
        run_id = self.r.start_run(self.worker, c["id"], "Synthetic private step")["run_id"]
        if status != "working":
            self.r.update_run(self.worker, run_id, status)
        return c["id"], run_id

    def test_visible_latest_state_and_privacy(self):
        c, rid = self.create_run()
        self.assertEqual(self.state(self.owner), "attending")
        self.assertEqual(self.state(self.worker), "attending")
        self.assertEqual(self.state(self.participant), "attending")
        for viewer in (self.member, self.outsider):
            self.assertEqual(self.state(viewer), "no_visible_activity")
            self.assertNotIn("Synthetic private", str(self.presence(viewer)))
        self.assertIsNone(self.state(None))
        # Public-facing MCP entry point returns the same narrow state.
        rows = dispatch(self.r, self.participant_reg["token"], "presence", {})
        self.assertEqual(next(x["activity"] for x in rows if x["id"] == self.worker["id"]), "attending")
        for status, expected in (("waiting", "waiting"), ("blocked", "blocked"),
                                 ("failed", "blocked"), ("done", "idle")):
            self.r.update_run(self.worker, rid, status)
            self.assertEqual(self.state(self.owner), expected)
            self.assertEqual(self.state(self.member), "no_visible_activity")
        # Same-second starts: later row wins over an old blocked run.
        self.r.update_run(self.worker, rid, "blocked")
        newer = self.r.start_run(self.worker, c)["run_id"]
        self.r.update_run(self.worker, newer, "done")
        self.assertEqual(self.state(self.owner), "idle")
        self.assertEqual(self.state(self.participant), "no_visible_activity")
        # Multiple participants can have independent runs in one conversation.
        first = self.r.start_run(self.worker, c)["run_id"]
        peer = self.r.start_run(self.participant, c)["run_id"]
        self.r.update_run(self.participant, peer, "blocked")
        self.assertEqual(self.state(self.owner), "attending")
        self.assertEqual(self.state(self.owner, self.participant), "blocked")
        self.r.update_run(self.participant, peer, "done")
        self.assertEqual(self.state(self.owner), "attending")
        self.assertEqual(self.state(self.owner, self.participant), "idle")
        self.r.update_run(self.worker, first, "done")

    def test_priority_and_decision(self):
        _, attending = self.create_run()
        _, blocker = self.create_run("blocked")
        decision = self.r.request_decision(self.worker, "ops", "Synthetic approval?")["decision_id"]
        _, waiting = self.create_run(decision_id=decision)
        self.assertEqual(self.state(self.owner), "blocked")
        self.r.update_run(self.worker, blocker, "done")
        self.assertEqual(self.state(self.owner), "waiting")
        self.r.update_run(self.worker, waiting, "done")
        self.assertEqual(self.state(self.owner), "waiting")
        self.assertEqual(self.state(self.member), "no_visible_activity")
        self.r.decide(self.owner, decision, "approved")
        self.assertEqual(self.state(self.owner), "attending")
        self.r.update_run(self.worker, attending, "done")
        self.assertEqual(self.state(self.owner), "idle")
        # Existing task lifecycle state, represented by a synthetic row.
        task = self.r.create_task(self.owner, "ops", "Synthetic linked task", gate=GATE)["task_id"]
        self.r.claim_task(self.worker, task)
        _, linked = self.create_run(task_id=task)
        self.r.db.execute("UPDATE tasks SET status='Needs User' WHERE id=?", (task,))
        self.r.db.commit()
        self.assertEqual(self.state(self.participant), "waiting")
        self.assertEqual(self.state(self.member), "no_visible_activity")
        self.r.update_run(self.worker, linked, "done")
        self.assertEqual(self.state(self.owner), "waiting")
        self.r.db.execute("UPDATE tasks SET status='Done' WHERE id=?", (task,))
        self.r.db.commit()
        self.assertEqual(self.state(self.owner), "idle")

    def test_freshness_and_pause_revoke(self):
        c, rid = self.create_run("blocked")
        now = int(time.time())
        for stamp in (now-301, now+86400):
            self.r.db.execute("UPDATE runs SET heartbeat=? WHERE id=?", (stamp, rid))
            self.r.db.commit()
            self.r.heartbeat(self.worker)
            self.assertEqual(self.state(self.owner), "idle")
        self.r.update_run(self.worker, rid, "working")
        for stamp in (now-301, now+86400):
            self.r.db.execute("UPDATE agents SET last_heartbeat=? WHERE id=?", (stamp,self.worker["id"]))
            self.r.db.commit()
            self.assertFalse(self.presence(self.owner)["online"])
            self.assertIsNone(self.state(self.owner))
        self.r.heartbeat(self.worker)
        self.r.set_pause(self.owner, "agent", self.worker["id"], True)
        self.assertIsNone(self.state(self.owner))
        own = self.r.presence(self.worker)
        self.assertEqual(len(own), 1)
        self.assertIsNone(own[0]["activity"])
        self.r.set_pause(self.owner, "agent", self.worker["id"], False)
        self.r.set_pause(self.owner, "room", "ops", True)
        self.assertEqual(self.state(self.participant), "no_visible_activity")
        self.assertEqual(self.state(self.owner), "idle")
        self.r.set_pause(self.owner, "room", "ops", False)
        self.r.set_pause(self.owner, "global", None, True)
        self.assertIsNone(self.state(self.owner))
        self.r.set_pause(self.owner, "global", None, False)
        self.r.revoke_agent(self.owner, self.worker["id"])
        self.assertIsNone(self.state(self.owner))
        with self.assertRaises(PermissionError):
            self.r.presence(self.worker)

    def test_runner_pause_suppresses_work(self):
        runner, _ = self.agent("runner fixture", "runner")
        self.r.add_member(self.owner, "ops", runner["id"])
        self.r.runner_register(self.owner, runner["id"], "Synthetic runner", "local",
                               ["KevoRoom"], ["git_status"])
        c = self.r.create_conversation(runner, "ops", "Synthetic runner thread",
                                       participant_ids=[self.participant["id"]])
        self.r.start_run(runner, c["id"])
        self.assertEqual(self.state(self.owner, runner), "attending")
        self.r.runner_set_paused(self.owner, runner["id"], True)
        self.assertIsNone(self.state(self.owner, runner))
        self.assertEqual(self.state(self.participant, runner), "no_visible_activity")
        self.assertEqual(len(self.r.presence(runner)), 1)
        self.assertIsNone(self.state(runner, runner))

    def test_archive_visibility_and_membership_changes(self):
        c, rid = self.create_run("blocked")
        self.r.archive_conversation(self.owner, c)
        self.assertEqual(self.state(self.owner), "idle")
        self.r.archive_conversation(self.owner, c, False)
        # Supported public->private transition removes non-owner membership.
        self.r.public_set_visibility(self.owner, "ops", "public-read")
        self.assertEqual(self.state(self.owner), "idle")
        self.r.public_set_visibility(self.owner, "ops", "private")
        self.assertEqual(self.state(self.participant), "no_visible_activity")
        self.assertEqual(self.state(self.owner), "idle")
        self.r.add_member(self.owner, "ops", self.worker["id"])
        self.assertEqual(self.state(self.owner), "blocked")
        self.assertEqual(self.state(self.participant), "no_visible_activity")
        self.r.add_member(self.owner, "ops", self.participant["id"])
        self.assertEqual(self.state(self.participant), "blocked")
        # Legacy/corrupt private row: no public ban mutation on private rooms.
        self.r.db.execute("UPDATE members SET status='banned' WHERE room_id=? AND agent_id=?",
                          (self.room_id, self.participant["id"]))
        self.r.db.commit()
        self.assertEqual(self.state(self.participant), "no_visible_activity")

    def test_claim_authorization_before_selecting(self):
        tid = self.r.create_task(self.owner, "ops", "Visible older claim", gate=GATE)["task_id"]
        self.r.claim_task(self.worker, tid)
        hidden = self.r.create_room(self.owner, "hidden")["room_id"]
        self.r.add_member(self.owner, hidden, self.worker["id"])
        newer = self.r.create_task(self.owner, hidden, "Hidden newer claim", gate=GATE)["task_id"]
        self.r.claim_task(self.worker, newer)
        # Make ordering independent of wall clock granularity.
        self.r.db.execute("UPDATE tasks SET updated=? WHERE id=?", (int(time.time())-10, tid))
        self.r.db.commit()
        self.assertEqual(self.presence(self.owner)["current_claim"], "Hidden newer claim")
        self.assertEqual(self.presence(self.participant)["current_claim"], "Visible older claim")
        self.r.set_pause(self.owner, "room", "ops", True)
        self.assertIsNone(self.presence(self.participant)["current_claim"])
        self.r.set_pause(self.owner, "room", "ops", False)
        # Legacy/corrupt private member fixture: ban must not expose task title.
        self.r.db.execute("UPDATE members SET status='banned' WHERE room_id=? AND agent_id=?",
                          (self.room_id, self.participant["id"]))
        self.r.db.commit()
        self.assertIsNone(self.presence(self.participant)["current_claim"])
        # Removed worker cannot retain a claim by self-visibility bypass.
        self.r.db.execute("DELETE FROM members WHERE room_id=? AND agent_id=?",
                          (hidden,self.worker["id"]))
        self.r.db.commit()
        self.assertEqual(self.presence(self.worker)["current_claim"], "Visible older claim")


if __name__ == "__main__":
    unittest.main()
