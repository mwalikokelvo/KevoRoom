import time
import unittest

from kevoroom.attention import needs_you
from kevoroom.core import Room
from kevoroom.prompting import GATE_TEMPLATE as GATE
from kevoroom.server import dispatch


class NeedsYouTest(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        self.owner_reg = self.room.register_agent("owner", "owner")
        self.owner = self.room.auth(self.owner_reg["token"])
        self.bot = self.room.register_agent(
            "builder", "builder", ["read", "post", "claim", "verify"])
        self.builder = self.room.auth(self.bot["token"])
        self.out = self.room.register_agent("outsider", "lane", ["read"])
        self.outsider = self.room.auth(self.out["token"])
        self.room.create_room(self.owner, "ops")
        self.room.add_member(self.owner, "ops", self.bot["agent_id"])
        self.now = int(time.time())

    def _task(self, title, status=None, age=0, holder=None, lease=None):
        tid = self.room.create_task(self.builder, "ops", title,
                                    gate=GATE)["task_id"]
        self.room.db.execute(
            "UPDATE tasks SET status=?,owner_id=?,updated=?,"
            "lease_expires=? WHERE id=?",
            (status or "Queued", holder, self.now - age,
             lease or 0, tid))
        self.room.db.commit()
        return tid

    def test_ranked_typed_oldest_first_with_tiers(self):
        self.room.request_decision(self.builder, "ops", "Ship it?", "Yes")
        self._task("Answer me", "Needs User", age=90000)       # escalated
        self._task("Unblock me", "Blocked", age=20000)         # stale
        self._task("Review me", "In review", age=5000,
                   holder=self.bot["agent_id"])                # aging
        self._task("Silent claim", "Claimed", age=99999,
                   holder=self.bot["agent_id"], lease=self.now - 7200)
        self._task("Fine", "In flight", holder=self.bot["agent_id"],
                   lease=self.now + 3600)                      # excluded
        self._task("Done thing", "Done", age=99999)            # excluded
        out = needs_you(self.room, self.owner, now=self.now)
        kinds = [i["kind"] for i in out["items"]]
        self.assertEqual(kinds, ["needs_user", "decision", "blocked_task",
                                 "stale_claim", "in_review"])
        self.assertEqual(out["next_action"]["action"], "answer")
        self.assertEqual(out["items"][0]["tier"], "escalated")
        self.assertEqual(out["items"][2]["tier"], "stale")
        self.assertEqual(out["items"][4]["action"], "verify")
        self.assertTrue(all(i["actionable"] for i in out["items"]))
        self.assertEqual(out["total"], 5)
        self.assertFalse(out["truncated"])

    def test_builder_never_sees_own_review_and_partner_scope(self):
        self._task("Review mine", "In review", holder=self.bot["agent_id"])
        self._task("Needs owner", "Needs User")
        self.room.request_decision(self.builder, "ops", "Ship?", "Yes")
        mine = needs_you(self.room, self.builder, now=self.now)
        kinds = [i["kind"] for i in mine["items"]]
        self.assertNotIn("in_review", kinds)   # cannot verify own work
        self.assertNotIn("decision", kinds)    # approver is the owner
        needs = [i for i in mine["items"] if i["kind"] == "needs_user"][0]
        self.assertFalse(needs["actionable"])
        self.assertEqual(needs["waiting_on"], "owner")
        # Non-member sees nothing from the room.
        self.assertEqual(
            needs_you(self.room, self.outsider, now=self.now)["total"], 0)

    def test_public_and_paused_and_revoked(self):
        self.room.create_room(self.owner, "pub", visibility="public-read")
        pub = self.room._room("pub")
        self.room.db.execute(
            "INSERT INTO tasks(id,room_id,title,repo,status,created,updated)"
            " VALUES('pubtask',?,'Public task','','Needs User',?,?)",
            (pub["id"], self.now, self.now))
        self.room.db.commit()
        self.assertEqual(
            needs_you(self.room, self.owner, now=self.now)["total"], 0)
        self._task("Private need", "Needs User")
        self.room.set_pause(self.owner, "global", paused=True)
        paused = needs_you(self.room, self.builder, now=self.now)
        self.assertTrue(paused["paused"])
        self.assertEqual(paused["items"], [])
        # Owner still sees the queue while paused (to resume/decide).
        self.assertEqual(
            needs_you(self.room, self.owner, now=self.now)["total"], 1)
        self.room.revoke_agent(self.owner, self.bot["agent_id"])
        with self.assertRaises(PermissionError):
            needs_you(self.room, self.builder, now=self.now)

    def test_latest_run_only_blocked_and_waiting(self):
        conv = self.room.create_conversation(self.builder, "ops", "Thread")
        run = self.room.start_run(self.builder, conv["id"], "step")
        self.room.update_run(self.builder, run["run_id"], "blocked", "CI red")
        out = needs_you(self.room, self.owner, now=self.now)
        blocked = [i for i in out["items"] if i["kind"] == "blocked_run"]
        self.assertEqual(len(blocked), 1)
        self.assertEqual(blocked[0]["detail"], "CI red")
        self.assertEqual(blocked[0]["conversation_id"], conv["id"])
        # Recovery supersedes: blocked run no longer haunts the queue.
        run2 = self.room.start_run(self.builder, conv["id"], "retry")
        self.room.update_run(self.builder, run2["run_id"], "waiting",
                             "need input")
        kinds = [i["kind"] for i in
                 needs_you(self.room, self.owner, now=self.now)["items"]]
        self.assertNotIn("blocked_run", kinds)
        self.assertIn("waiting_run", kinds)

    def test_dispatch_route(self):
        self._task("Via api", "Needs User")
        out = dispatch(self.room, self.owner_reg["token"], "needs_you", {})
        self.assertEqual(out["total"], 1)
        self.assertEqual(out["items"][0]["kind"], "needs_user")


if __name__ == "__main__":
    unittest.main()
