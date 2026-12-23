import time
import unittest

from kevoroom.attention import needs_you
from kevoroom.core import Room
from kevoroom.review_steer import (BODY_CAP, ack_review, ack_steer,
                                   close_review, list_reviews, list_steer,
                                   request_review, send_steer)
from kevoroom.server import TOOLS, dispatch


class ReviewSteerTest(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        self.owner_reg = self.room.register_agent("owner", "owner")
        self.owner = self.room.auth(self.owner_reg["token"])
        self.a_reg = self.room.register_agent("builder", "builder",
                                              ["read", "post"])
        self.builder = self.room.auth(self.a_reg["token"])
        self.b_reg = self.room.register_agent("reviewer", "lane",
                                              ["read", "verify"])
        self.reviewer = self.room.auth(self.b_reg["token"])
        self.out_reg = self.room.register_agent("outsider", "lane", ["read"])
        self.outsider = self.room.auth(self.out_reg["token"])
        self.room.create_room(self.owner, "ops")
        self.room.add_member(self.owner, "ops", self.a_reg["agent_id"])
        self.room.add_member(self.owner, "ops", self.b_reg["agent_id"])
        self.now = int(time.time())

    # -- review ---------------------------------------------------------
    def test_reviewer_must_differ_from_requester(self):
        with self.assertRaises(PermissionError):
            request_review(self.room, self.builder, "ops", "builder",
                           "pr:1")
        with self.assertRaises(PermissionError):  # by id, and owner too
            request_review(self.room, self.owner, "ops",
                           self.owner_reg["agent_id"], "pr:1")
        with self.assertRaises(PermissionError):  # non-member reviewer
            request_review(self.room, self.builder, "ops", "outsider",
                           "pr:1")
        with self.assertRaises(ValueError):  # subject ref required/capped
            request_review(self.room, self.builder, "ops", "reviewer", "")
        with self.assertRaises(ValueError):
            request_review(self.room, self.builder, "ops", "reviewer",
                           "x" * 201)
        with self.assertRaises(ValueError):  # ack timeout bounded
            request_review(self.room, self.builder, "ops", "reviewer",
                           "pr:1", ack_timeout_seconds=0)

    def test_review_lifecycle_reviewer_only(self):
        out = request_review(self.room, self.builder, "ops", "reviewer",
                             "pr:116", title="attention queue",
                             now=self.now)
        rid = out["review_id"]
        self.assertEqual(out["status"], "requested")
        with self.assertRaises(PermissionError):  # requester cannot ack
            ack_review(self.room, self.builder, rid)
        with self.assertRaises(PermissionError):  # nor can the owner
            ack_review(self.room, self.owner, rid)
        self.assertEqual(ack_review(self.room, self.reviewer, rid)
                         ["status"], "acknowledged")
        with self.assertRaises(ValueError):  # no double-ack
            ack_review(self.room, self.reviewer, rid)
        with self.assertRaises(ValueError):  # outcome is typed
            close_review(self.room, self.reviewer, rid, "approved")
        self.assertEqual(close_review(self.room, self.reviewer, rid,
                                      "done", note="checked")["status"],
                         "done")
        with self.assertRaises(ValueError):  # terminal
            close_review(self.room, self.reviewer, rid, "declined")
        self.assertEqual(list_reviews(self.room, self.reviewer), [])
        # Decline straight from requested also works.
        rid2 = request_review(self.room, self.builder, "ops", "reviewer",
                              "pr:2")["review_id"]
        self.assertEqual(close_review(self.room, self.reviewer, rid2,
                                      "declined")["status"], "declined")
        # Outsider sees nothing; requester sees own history.
        self.assertEqual(list_reviews(self.room, self.outsider,
                                      pending_only=False), [])
        self.assertEqual(len(list_reviews(self.room, self.builder,
                                          pending_only=False)), 2)

    def test_ack_timeout_derives_escalated_attention(self):
        out = request_review(self.room, self.builder, "ops", "reviewer",
                             "pr:9", ack_timeout_seconds=60, now=self.now)
        before = needs_you(self.room, self.reviewer, now=self.now + 30)
        item = [i for i in before["items"]
                if i["kind"] == "review_request"][0]
        self.assertTrue(item["actionable"])
        self.assertEqual(item["action"], "ack_review")
        self.assertNotEqual(item["tier"], "escalated")
        after = needs_you(self.room, self.reviewer, now=self.now + 61)
        esc = [i for i in after["items"]
               if i["kind"] == "review_escalated"][0]
        self.assertEqual(esc["tier"], "escalated")
        self.assertEqual(esc["rank"], 0)
        self.assertEqual(esc["ref"], out["review_id"])
        # Requester sees it waiting on the reviewer, not actionable;
        # an unrelated member view (outsider) sees nothing.
        req = needs_you(self.room, self.builder, now=self.now + 61)
        mine = [i for i in req["items"]
                if i["kind"] == "review_escalated"][0]
        self.assertFalse(mine["actionable"])
        self.assertEqual(mine["waiting_on"], "reviewer")
        self.assertEqual(
            needs_you(self.room, self.outsider, now=self.now + 61)["total"],
            0)
        # Acknowledging clears the escalation (now close is the action).
        ack_review(self.room, self.reviewer, out["review_id"])
        kinds = [(i["kind"], i["action"]) for i in
                 needs_you(self.room, self.reviewer,
                           now=self.now + 9999)["items"]]
        self.assertIn(("review_request", "close_review"), kinds)
        self.assertNotIn("review_escalated", [k for k, _ in kinds])

    # -- steering ---------------------------------------------------------
    def test_steer_modes_owner_only_caps_and_ack(self):
        for mode in ("queue", "steer", "interrupt"):
            out = send_steer(self.room, self.owner, "ops", "builder",
                             "session-1", mode, "adjust the plan")
            self.assertEqual(out["mode"], mode)
        with self.assertRaises(ValueError):  # typed modes only
            send_steer(self.room, self.owner, "ops", "builder",
                       "session-1", "shell", "ls")
        with self.assertRaises(PermissionError):  # owner-only sender
            send_steer(self.room, self.builder, "ops", "reviewer",
                       "session-1", "steer", "do it")
        with self.assertRaises(ValueError):  # body cap
            send_steer(self.room, self.owner, "ops", "builder",
                       "session-1", "steer", "x" * (BODY_CAP + 1))
        with self.assertRaises(ValueError):  # named session required
            send_steer(self.room, self.owner, "ops", "builder", "",
                       "steer", "hi")
        with self.assertRaises(PermissionError):  # target must be member
            send_steer(self.room, self.owner, "ops", "outsider",
                       "session-1", "steer", "hi")
        pending = list_steer(self.room, self.builder)
        self.assertEqual([p["mode"] for p in pending],
                         ["queue", "steer", "interrupt"])
        self.assertEqual(list_steer(self.room, self.reviewer), [])
        # Pending steer surfaces in attention, body never shown.
        items = needs_you(self.room, self.builder, now=self.now)["items"]
        steer = [i for i in items if i["kind"] == "steer_pending"]
        self.assertEqual(len(steer), 3)
        self.assertTrue(all(i["actionable"] for i in steer))
        self.assertNotIn("adjust the plan", str(items))
        with self.assertRaises(PermissionError):  # only named target acks
            ack_steer(self.room, self.reviewer, pending[0]["id"])
        ack_steer(self.room, self.builder, pending[0]["id"])
        self.assertEqual(len(list_steer(self.room, self.builder)), 2)
        with self.assertRaises(ValueError):
            ack_steer(self.room, self.builder, pending[0]["id"])

    def test_e2ee_body_blind_and_public_refused(self):
        self.room.create_room(self.owner, "vault", e2ee=True)
        self.room.add_member(self.owner, "vault", self.a_reg["agent_id"])
        self.room.add_member(self.owner, "vault", self.b_reg["agent_id"])
        with self.assertRaises(ValueError):  # steer body refused in E2EE
            send_steer(self.room, self.owner, "vault", "builder",
                       "session-1", "steer", "secret plan")
        out = send_steer(self.room, self.owner, "vault", "builder",
                         "session-1", "interrupt")  # metadata only
        self.assertEqual(out["status"], "pending")
        self.assertEqual(list_steer(self.room, self.builder)[0]["body"], "")
        with self.assertRaises(ValueError):  # review title refused
            request_review(self.room, self.builder, "vault", "reviewer",
                           "pr:3", title="free text")
        rid = request_review(self.room, self.builder, "vault", "reviewer",
                             "pr:3")["review_id"]
        with self.assertRaises(ValueError):  # close note refused
            close_review(self.room, self.reviewer, rid, "done",
                         note="free text")
        self.assertEqual(close_review(self.room, self.reviewer, rid,
                                      "done")["status"], "done")
        self.room.create_room(self.owner, "pub", visibility="public-read")
        with self.assertRaises(PermissionError):
            send_steer(self.room, self.owner, "pub", "owner",
                       "session-1", "steer", "hi")
        with self.assertRaises(PermissionError):
            request_review(self.room, self.owner, "pub", "reviewer", "pr:4")

    # -- banned / removed / converted rooms -----------------------------
    def _set_member_status(self, agent_id, status, room="ops"):
        self.room.db.execute(
            "UPDATE members SET status=? WHERE room_id=? AND agent_id=?",
            (status, self.room._room(room)["id"], agent_id))
        self.room.db.commit()

    def _drop_member(self, agent_id, room="ops"):
        self.room.db.execute(
            "DELETE FROM members WHERE room_id=? AND agent_id=?",
            (self.room._room(room)["id"], agent_id))
        self.room.db.commit()

    def test_banned_reviewer_refused_and_loses_access(self):
        self._set_member_status(self.b_reg["agent_id"], "banned")
        with self.assertRaises(PermissionError):  # not assignable
            request_review(self.room, self.builder, "ops", "reviewer",
                           "pr:1")
        with self.assertRaises(PermissionError):  # nor a steer target
            send_steer(self.room, self.owner, "ops", "reviewer",
                       "session-1", "steer", "hi")
        self._set_member_status(self.b_reg["agent_id"], "active")
        rid = request_review(self.room, self.builder, "ops", "reviewer",
                             "pr:2", title="private title")["review_id"]
        self._set_member_status(self.b_reg["agent_id"], "banned")
        # Banned after creation: no list (title), no ack, no close.
        self.assertEqual(list_reviews(self.room, self.reviewer,
                                      pending_only=False), [])
        with self.assertRaises(PermissionError):
            ack_review(self.room, self.reviewer, rid)
        with self.assertRaises(PermissionError):
            close_review(self.room, self.reviewer, rid, "done")
        # Member requester and owner still see it; banned requester
        # loses the same access.
        self.assertEqual(len(list_reviews(self.room, self.builder)), 1)
        self.assertEqual(len(list_reviews(self.room, self.owner)), 1)
        self._set_member_status(self.a_reg["agent_id"], "banned")
        self.assertEqual(list_reviews(self.room, self.builder,
                                      pending_only=False), [])

    def test_removed_reviewer_and_steer_target_lose_access(self):
        rid = request_review(self.room, self.builder, "ops", "reviewer",
                             "pr:3", title="private title")["review_id"]
        sid = send_steer(self.room, self.owner, "ops", "builder",
                         "session-1", "steer",
                         "private body")["steer_id"]
        self._drop_member(self.b_reg["agent_id"])  # reviewer removed
        self.assertEqual(list_reviews(self.room, self.reviewer,
                                      pending_only=False), [])
        with self.assertRaises(PermissionError):
            ack_review(self.room, self.reviewer, rid)
        with self.assertRaises(PermissionError):
            close_review(self.room, self.reviewer, rid, "done")
        self._drop_member(self.a_reg["agent_id"])  # target/requester
        self.assertEqual(list_steer(self.room, self.builder,
                                    pending_only=False), [])
        with self.assertRaises(PermissionError):
            ack_steer(self.room, self.builder, sid)
        self.assertEqual(list_reviews(self.room, self.builder,
                                      pending_only=False), [])
        # Owner oversight is unaffected.
        self.assertEqual(len(list_reviews(self.room, self.owner)), 1)
        self.assertEqual(len(list_steer(self.room, self.owner)), 1)

    def test_public_conversion_freezes_then_exmembers_lose_access(self):
        rid = request_review(self.room, self.builder, "ops", "reviewer",
                             "pr:4", title="private title")["review_id"]
        sid = send_steer(self.room, self.owner, "ops", "builder",
                         "session-1", "steer",
                         "private body")["steer_id"]
        # Private -> public after creation: ack/close/steer-ack are
        # refused at action time, lists hide the records.
        self.room.public_set_visibility(self.owner, "ops", "public-read")
        with self.assertRaises(PermissionError):
            ack_review(self.room, self.reviewer, rid)
        with self.assertRaises(PermissionError):
            close_review(self.room, self.reviewer, rid, "done")
        with self.assertRaises(PermissionError):
            ack_steer(self.room, self.builder, sid)
        self.assertEqual(list_reviews(self.room, self.reviewer), [])
        self.assertEqual(list_steer(self.room, self.builder), [])
        # Public -> private deletes non-owner member rows: the
        # ex-members keep neither bodies nor ack/close authority,
        # even though the room is private again.
        self.room.public_set_visibility(self.owner, "ops", "private")
        self.assertFalse(self.room._is_member(
            self.room._room("ops")["id"], self.b_reg["agent_id"]))
        self.assertEqual(list_reviews(self.room, self.reviewer,
                                      pending_only=False), [])
        self.assertEqual(list_steer(self.room, self.builder,
                                    pending_only=False), [])
        with self.assertRaises(PermissionError):
            ack_review(self.room, self.reviewer, rid)
        with self.assertRaises(PermissionError):
            close_review(self.room, self.reviewer, rid, "done")
        with self.assertRaises(PermissionError):
            ack_steer(self.room, self.builder, sid)
        self.assertEqual(len(list_reviews(self.room, self.owner)), 1)
        self.assertEqual(len(list_steer(self.room, self.owner)), 1)

    def test_owner_nonmember_exception_and_partner_room_steer(self):
        # Partner-created room: owner holds no member row there.
        self.room.create_room(self.builder, "partner")
        self.assertFalse(self.room._is_member(
            self.room._room("partner")["id"], self.owner_reg["agent_id"]))
        # Owner is still assignable as reviewer and can ack/close.
        rid = request_review(self.room, self.builder, "partner",
                             "owner", "pr:5")["review_id"]
        self.assertEqual(ack_review(self.room, self.owner, rid)
                         ["status"], "acknowledged")
        self.assertEqual(close_review(self.room, self.owner, rid,
                                      "done")["status"], "done")
        # Owner can steer into the partner room and request a
        # review there, symmetrically, without joining first.
        sid = send_steer(self.room, self.owner, "partner", "builder",
                         "session-1", "steer", "adjust")["steer_id"]
        self.assertEqual(list_steer(self.room, self.builder)[0]["body"],
                         "adjust")
        self.assertEqual(ack_steer(self.room, self.builder, sid)
                         ["status"], "acknowledged")
        rid2 = request_review(self.room, self.owner, "partner",
                              "builder", "pr:6")["review_id"]
        self.assertEqual(ack_review(self.room, self.builder, rid2)
                         ["status"], "acknowledged")

    def test_resolve_agent_id_wins_over_namesake(self):
        # An agent named exactly another agent's id must not shadow
        # the id: resolving by that string names the id's owner.
        self.room.register_agent(self.a_reg["agent_id"], "lane",
                                 ["read"])
        out = request_review(self.room, self.reviewer, "ops",
                             self.a_reg["agent_id"], "pr:7")
        self.assertEqual(out["reviewer_id"], self.a_reg["agent_id"])

    def test_dispatch_and_tools_no_command_field(self):
        for tool in ("request_review", "ack_review", "close_review",
                     "list_reviews", "send_steer", "list_steer",
                     "ack_steer"):
            self.assertIn(tool, TOOLS)
        out = dispatch(self.room, self.a_reg["token"], "request_review",
                       {"room": "ops", "reviewer": "reviewer",
                        "subject_ref": "pr:5"})
        self.assertEqual(out["status"], "requested")
        # A command/shell arg is not part of the typed record: it is
        # neither stored nor executed, only mode+body are.
        steer = dispatch(self.room, self.owner_reg["token"], "send_steer",
                         {"room": "ops", "target": "builder",
                          "session_ref": "session-9", "mode": "queue",
                          "body": "next: tests", "command": "rm -rf /",
                          "shell": "id"})
        rows = dispatch(self.room, self.a_reg["token"], "list_steer", {})
        row = [r for r in rows if r["id"] == steer["steer_id"]][0]
        self.assertNotIn("command", row)
        self.assertNotIn("shell", row)
        self.assertEqual(row["body"], "next: tests")


if __name__ == "__main__":
    unittest.main()
