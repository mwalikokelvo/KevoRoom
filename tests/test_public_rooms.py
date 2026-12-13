import unittest
from kevoroom import Room
from kevoroom.server import dispatch
from kevoroom.prompting import GATE_TEMPLATE as GATE

class PublicRoomsTest(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        k = self.r.register_agent("kelvin", "owner")
        self.kelvin = self.r.auth(k["token"]); self.owner_token = k["token"]
        def agent(name, role="agent", kind=None):
            a = self.r.register_agent(name, role, kind=kind)
            return self.r.auth(a["token"]), a["agent_id"], a["token"]
        self.kevo, self.kevo_id, _ = agent("kevo", "reviewer")          # AI
        self.guest, self.guest_id, self.guest_token = agent("guest", "member", "human")
        self.guest2, self.guest2_id, _ = agent("guest2", "member", "human")
        self.mod, self.mod_id, _ = agent("mod", "member", "human")
        self.r.create_room(self.kelvin, "ops")
        self.r.create_room(self.kelvin, "showcase", visibility="public-read")
        self.r.create_room(self.kelvin, "community", visibility="public-join")
        self.r.public_configure(self.kelvin, "community", slowmode_seconds=0,
                                rate_limit_per_hour=3)

    def join(self, who=None):
        who = who or self.guest
        req = self.r.public_join_request(who, "community", "hello")
        self.r.public_review_join(self.kelvin, req["request_id"], True)
        return req

    def test_owner_only_public_creation_and_configure(self):
        with self.assertRaises(PermissionError):
            self.r.create_room(self.kevo, "rogue", visibility="public-join")
        with self.assertRaises(PermissionError):
            self.r.public_configure(self.kevo, "community", rules="mine")
        with self.assertRaises(PermissionError):
            self.r.public_set_paused(self.kevo, True)
        info = self.r.public_info(self.guest, "showcase")
        self.assertIn("never grant", info["authority"])
        self.assertEqual({r["name"] for r in self.r.public_list(self.guest)},
                         {"showcase", "community"})

    def test_public_read_showcase_ai_labelled(self):
        self.r.add_member(self.kelvin, "showcase", self.kevo_id)
        posted = self.r.post_message(self.kevo, "showcase", "AnF update")
        # AI partner is a plain member: pre-moderated until trusted.
        self.assertEqual(posted["moderation_status"], "pending")
        self.assertTrue(posted["ai_generated"])
        self.assertEqual(self.r.list_messages(self.guest, "showcase"), [])
        self.r.moderation_message(self.kelvin, posted["message_id"], "approve")
        msgs = self.r.list_messages(self.guest, "showcase")
        self.assertEqual(msgs[0]["author_label"], "AI")
        self.assertTrue(msgs[0]["ai_generated"])
        with self.assertRaises(PermissionError):  # outsider cannot post
            self.r.post_message(self.guest, "showcase", "hi")
        own = self.r.post_message(self.kelvin, "showcase", "Welcome")
        self.assertEqual(own["author_label"], "Human")
        self.assertEqual(own["moderation_status"], "visible")

    def test_moderated_join_flow(self):
        with self.assertRaises(PermissionError):  # no auto-join on write
            self.r.post_message(self.guest, "community", "hi")
        req = self.r.public_join_request(self.guest, "community", "please")
        again = self.r.public_join_request(self.guest, "community", "please")
        self.assertEqual(again["request_id"], req["request_id"])  # idempotent pending
        queue = self.r.moderation_queue(self.kelvin)
        self.assertEqual(queue["counts"]["join_requests"], 1)
        with self.assertRaises(PermissionError):  # guest cannot self-approve
            self.r.public_review_join(self.guest, req["request_id"], True)
        self.r.public_review_join(self.kelvin, req["request_id"], True)
        with self.assertRaises(ValueError):  # already reviewed
            self.r.public_review_join(self.kelvin, req["request_id"], True)
        posted = self.r.post_message(self.guest, "community", "first post")
        self.assertEqual(posted["moderation_status"], "pending")  # pre-moderation
        self.assertEqual(self.r.list_messages(self.guest2, "community"), [])
        self.assertEqual(len(self.r.list_messages(self.guest, "community")), 1)  # author sees own
        self.r.moderation_message(self.kelvin, posted["message_id"], "approve")
        self.assertEqual(len(self.r.list_messages(self.guest2, "community")), 1)

    def test_join_rejection_and_rate_limit(self):
        for i in range(3):
            name = f"hopeful{i}"
            a = self.r.register_agent(name, "member", kind="human")
            who = self.r.auth(a["token"])
            req = self.r.public_join_request(who, "community")
            self.r.public_review_join(self.kelvin, req["request_id"], False, "not yet")
        a = self.r.register_agent("hopeful3", "member", kind="human")
        who = self.r.auth(a["token"])
        # Per-agent limit: a fresh agent is fine, repeat requester is limited.
        self.assertTrue(self.r.public_join_request(who, "community")["request_id"])
        req = self.r.public_join_request(self.guest, "community")
        self.r.public_review_join(self.kelvin, req["request_id"], False)
        req = self.r.public_join_request(self.guest, "community")
        self.r.public_review_join(self.kelvin, req["request_id"], False)
        req = self.r.public_join_request(self.guest, "community")
        self.r.public_review_join(self.kelvin, req["request_id"], False)
        with self.assertRaises(PermissionError):
            self.r.public_join_request(self.guest, "community")

    def test_spam_abuse_controls(self):
        self.join()
        with self.assertRaises(ValueError):  # secret blocked
            self.r.post_message(self.guest, "community", "ghp_1234567890abcdefghij")
        with self.assertRaises(ValueError):  # personal data blocked
            self.r.post_message(self.guest, "community", "mail me a@b.example")
        with self.assertRaises(ValueError):  # links blocked for new members
            self.r.post_message(self.guest, "community", "see https://spam.example")
        with self.assertRaises(ValueError):  # too long
            self.r.post_message(self.guest, "community", "x" * 2001)
        self.r.post_message(self.guest, "community", "hello world")
        with self.assertRaises(ValueError):  # duplicate
            self.r.post_message(self.guest, "community", "Hello   world")
        self.r.post_message(self.guest, "community", "second")
        self.r.post_message(self.guest, "community", "third")
        with self.assertRaises(PermissionError):  # rate limit 3/hour
            self.r.post_message(self.guest, "community", "fourth")
        # Trusted members skip pre-moderation and member rate limits.
        self.r.moderation_member(self.kelvin, "community", self.guest_id, "trust")
        posted = self.r.post_message(self.guest, "community", "trusted post")
        self.assertEqual(posted["moderation_status"], "visible")

    def test_slowmode(self):
        self.r.public_configure(self.kelvin, "community", slowmode_seconds=600)
        self.join()
        self.r.post_message(self.guest, "community", "one")
        with self.assertRaises(PermissionError):
            self.r.post_message(self.guest, "community", "two")

    def test_report_takedown_appeal_restore(self):
        self.join()
        posted = self.r.post_message(self.guest, "community", "buy my stuff")
        self.r.moderation_message(self.kelvin, posted["message_id"], "approve")
        rep = self.r.moderation_report(self.guest2, posted["message_id"], "spam", "ads")
        with self.assertRaises(ValueError):  # duplicate open report
            self.r.moderation_report(self.guest2, posted["message_id"], "spam")
        with self.assertRaises(ValueError):  # own message
            self.r.moderation_report(self.guest, posted["message_id"], "spam")
        out = self.r.moderation_resolve_report(self.kelvin, rep["report_id"], "remove", "spam")
        msgs = self.r.list_messages(self.guest2, "community")
        self.assertEqual(msgs[0]["body"], "[removed by moderation]")
        appeal = self.r.moderation_appeal(self.guest, out["action_id"], "it was a joke")
        with self.assertRaises(ValueError):  # one pending appeal
            self.r.moderation_appeal(self.guest, out["action_id"], "again")
        with self.assertRaises(PermissionError):  # only affected member appeals
            self.r.moderation_appeal(self.guest2, out["action_id"], "me too")
        self.r.moderation_review_appeal(self.kelvin, appeal["appeal_id"], uphold=False,
                                        note="fair point")
        msgs = self.r.list_messages(self.guest2, "community")
        self.assertEqual(msgs[0]["body"], "buy my stuff")  # restored
        exp = self.r.export(self.kelvin)
        self.assertTrue(exp["moderation_reports"])
        self.assertTrue(exp["moderation_actions"])
        self.assertTrue(exp["moderation_appeals"])

    def test_mute_ban_unban_and_moderator_rules(self):
        self.join(); self.join(self.mod)
        self.r.moderation_member(self.kelvin, "community", self.mod_id, "moderator")
        # Moderator can work the queue but cannot promote moderators.
        req = self.r.public_join_request(self.guest2, "community")
        self.r.public_review_join(self.mod, req["request_id"], True)
        with self.assertRaises(PermissionError):
            self.r.moderation_member(self.mod, "community", self.guest_id, "moderator")
        with self.assertRaises(PermissionError):  # mods cannot moderate mods
            self.r.moderation_member(self.mod, "community", self.mod_id, "ban")
        mute = self.r.moderation_member(self.mod, "community", self.guest_id,
                                        "mute", minutes=60, reason="cool down")
        with self.assertRaises(PermissionError):
            self.r.post_message(self.guest, "community", "muted")
        appeal = self.r.moderation_appeal(self.guest, mute["action_id"], "sorry")
        self.r.moderation_review_appeal(self.kelvin, appeal["appeal_id"], uphold=False)
        self.assertTrue(self.r.post_message(self.guest, "community", "back")["message_id"])
        self.r.moderation_member(self.mod, "community", self.guest_id, "ban",
                                 reason="spam")
        with self.assertRaises(PermissionError):
            self.r.list_messages(self.guest, "community")
        self.assertNotIn("community",
                         {r["name"] for r in self.r.public_list(self.guest)})
        with self.assertRaises(PermissionError):  # add_member cannot unban
            self.r.add_member(self.kelvin, "community", self.guest_id)
        self.r.moderation_member(self.kelvin, "community", self.guest_id, "unban")
        self.assertIsInstance(self.r.list_messages(self.guest, "community"), list)

    def test_public_never_grants_authority(self):
        self.join()
        for fn in (lambda: self.r.create_task(self.guest, "community", "Merge it"),
                   lambda: self.r.create_task(self.kelvin, "community", "Release"),
                   lambda: self.r.request_decision(self.guest, "community", "Spend?"),
                   lambda: self.r.request_decision(self.kelvin, "community", "Spend?"),
                   lambda: self.r.list_tasks(self.guest, "community")):
            with self.assertRaises(PermissionError):
                fn()
        # Legacy public task/decision rows are inert.
        room = self.r._room("community")
        self.r.db.execute(
            "INSERT INTO tasks(id,room_id,title,repo,status,owner_id,"
            "lease_expires,evidence,verifier_id,created,updated,prompt_gate) "
            "VALUES('t1',?,'Legacy',NULL,'Queued',NULL,0,NULL,NULL,0,0,'')",
            (room["id"],))
        self.r.db.execute(
            "INSERT INTO decisions VALUES('d1',?,'Legacy?','', '[]',?,NULL,NULL,NULL,0,NULL)",
            (room["id"], self.kelvin["id"]))
        self.r.db.commit()
        with self.assertRaises(PermissionError):
            self.r.claim_task(self.guest, "t1")
        with self.assertRaises(PermissionError):
            self.r.decide(self.kelvin, "d1", "approved")
        self.assertEqual(self.r.inbox(self.guest)["queued_tasks"], [])
        dash = self.r.dashboard(self.kelvin)
        self.assertEqual(dash["counts"]["decisions"], 0)

    def test_kill_switch_and_room_pause(self):
        self.join()
        posted = self.r.post_message(self.guest, "community", "queued post")
        self.r.public_set_paused(self.kelvin, True)
        with self.assertRaises(PermissionError):
            self.r.list_messages(self.guest2, "community")
        with self.assertRaises(PermissionError):
            self.r.post_message(self.guest, "community", "during kill switch")
        with self.assertRaises(PermissionError):
            self.r.public_join_request(self.guest2, "community")
        # Owner still works the queue while paused.
        queue = self.r.moderation_queue(self.kelvin)
        self.assertTrue(queue["public_paused"])
        self.r.moderation_message(self.kelvin, posted["message_id"], "approve")
        self.r.public_set_paused(self.kelvin, False)
        self.assertEqual(len(self.r.list_messages(self.guest2, "community")), 1)
        # Existing room emergency stop also blocks public posting.
        self.r.set_pause(self.kelvin, "room", "community", True)
        with self.assertRaises(PermissionError):
            self.r.post_message(self.guest, "community", "paused room")

    def test_visibility_change_never_publishes_history(self):
        self.r.create_room(self.kelvin, "notes")
        self.r.post_message(self.kelvin, "notes", "private thought")
        self.r.public_set_visibility(self.kelvin, "notes", "public-read")
        self.assertEqual(self.r.list_messages(self.guest, "notes"), [])  # pending
        queue = self.r.moderation_queue(self.kelvin, "notes")
        self.assertEqual(queue["counts"]["pending_messages"], 1)
        # Ops rooms with tasks cannot go public at all.
        self.r.create_task(self.kelvin, "ops", "Secret work", gate=GATE)
        with self.assertRaises(PermissionError):
            self.r.public_set_visibility(self.kelvin, "ops", "public-read")
        with self.assertRaises(PermissionError):  # non-owner cannot flip visibility
            self.r.public_set_visibility(self.kevo, "notes", "private")

    def test_dispatch_surface(self):
        out = dispatch(self.r, self.guest_token, "public_list", {})
        self.assertEqual(len(out), 2)
        req = dispatch(self.r, self.guest_token, "public_join_request",
                       {"room": "community", "reason": "hi"})
        dispatch(self.r, self.owner_token, "public_review_join",
                 {"request_id": req["request_id"], "approve": True})
        posted = dispatch(self.r, self.guest_token, "post",
                          {"room": "community", "body": "via api"})
        self.assertEqual(posted["moderation_status"], "pending")
        queue = dispatch(self.r, self.owner_token, "moderation_queue", {})
        self.assertEqual(queue["counts"]["pending_messages"], 1)
        dash = dispatch(self.r, self.owner_token, "dashboard", {})
        self.assertEqual(dash["counts"]["moderation"], 1)
        self.assertFalse(dash["public_paused"])

if __name__ == "__main__":
    unittest.main()

class PublicRoomsReviewFixesTest(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        k = self.r.register_agent("kelvin", "owner")
        self.kelvin = self.r.auth(k["token"])
        def agent(name, role="member", kind="human"):
            a = self.r.register_agent(name, role, kind=kind)
            return self.r.auth(a["token"]), a["agent_id"]
        self.guest, self.guest_id = agent("guest")
        self.guest2, self.guest2_id = agent("guest2")
        self.mod, self.mod_id = agent("mod")
        self.r.create_room(self.kelvin, "community", visibility="public-join")
        self.r.public_configure(self.kelvin, "community", slowmode_seconds=0)

    def join(self, who):
        req = self.r.public_join_request(who, "community")
        self.r.public_review_join(self.kelvin, req["request_id"], True)

    def test_creator_not_auto_promoted_and_demotion_sticks(self):
        self.r.create_room(self.guest, "club")  # private, guest creator
        self.r.public_set_visibility(self.kelvin, "club", "public-join")
        self.r.public_list(self.guest)  # triggers _ensure
        with self.assertRaises(PermissionError):
            self.r.moderation_queue(self.guest, "club")
        self.join(self.mod)
        self.r.moderation_member(self.kelvin, "community", self.mod_id, "moderator")
        self.r.moderation_member(self.kelvin, "community", self.mod_id, "member")
        self.r.public_list(self.mod)
        with self.assertRaises(PermissionError):  # demotion not reversed
            self.r.moderation_queue(self.mod, "community")

    def test_stale_join_approval_cannot_unban(self):
        req = self.r.public_join_request(self.guest, "community")
        self.join(self.guest2)
        # Ban via membership row created by a prior join in another flow:
        self.r.add_member(self.kelvin, "community", self.guest_id)
        self.r.moderation_member(self.kelvin, "community", self.guest_id, "ban")
        # add_member closed the pending request; stale approval cannot unban.
        with self.assertRaises(ValueError):
            self.r.public_review_join(self.kelvin, req["request_id"], True)
        with self.assertRaises(PermissionError):
            self.r.post_message(self.guest, "community", "let me in")
        with self.assertRaises(ValueError):  # bool type confusion
            self.r.public_review_join(self.kelvin, req["request_id"], "false")

    def test_appeal_once_and_stale_and_owner_scope(self):
        self.join(self.guest); self.join(self.mod)
        self.r.moderation_member(self.kelvin, "community", self.mod_id, "moderator")
        posted = self.r.post_message(self.guest, "community", "spammy")
        self.r.moderation_message(self.kelvin, posted["message_id"], "approve")
        removed = self.r.moderation_message(self.kelvin, posted["message_id"],
                                            "remove", "spam")
        appeal = self.r.moderation_appeal(self.guest, removed["action_id"], "please")
        with self.assertRaises(PermissionError):  # mod cannot undo owner
            self.r.moderation_review_appeal(self.mod, appeal["appeal_id"], uphold=False)
        self.r.moderation_review_appeal(self.kelvin, appeal["appeal_id"], uphold=True)
        with self.assertRaises(ValueError):  # once per action, ever
            self.r.moderation_appeal(self.guest, removed["action_id"], "again")
        # Purge removed content (owner only).
        with self.assertRaises(PermissionError):
            self.r.moderation_message(self.mod, posted["message_id"], "purge")
        self.r.moderation_message(self.kelvin, posted["message_id"], "purge")
        exp = self.r.export(self.kelvin)
        self.assertNotIn("spammy", str(exp["messages"]))

    def test_conversion_membership_and_removed_stay_hidden(self):
        self.join(self.guest)
        posted = self.r.post_message(self.guest, "community", "bad post")
        self.r.moderation_message(self.kelvin, posted["message_id"], "approve")
        self.r.moderation_message(self.kelvin, posted["message_id"], "remove")
        self.r.public_set_visibility(self.kelvin, "community", "private")
        with self.assertRaises(PermissionError):  # public member not carried over
            self.r.list_messages(self.guest, "community")
        self.r.add_member(self.kelvin, "community", self.guest_id)
        msgs = self.r.list_messages(self.guest, "community")
        self.assertEqual(msgs[0]["body"], "[removed by moderation]")

    def test_emergency_stop_stops_moderators(self):
        self.join(self.guest); self.join(self.mod)
        self.r.moderation_member(self.kelvin, "community", self.mod_id, "moderator")
        posted = self.r.post_message(self.guest, "community", "pending one")
        self.r.set_pause(self.kelvin, "global", None, True)
        with self.assertRaises(PermissionError):
            self.r.moderation_message(self.mod, posted["message_id"], "approve")
        with self.assertRaises(PermissionError):
            self.r.list_messages(self.guest, "community")
        # Owner can still moderate during the stop.
        self.r.moderation_message(self.kelvin, posted["message_id"], "approve")
        self.r.set_pause(self.kelvin, "global", None, False)

    def test_moderator_hierarchy(self):
        self.join(self.mod)
        self.r.moderation_member(self.kelvin, "community", self.mod_id, "moderator")
        own = self.r.post_message(self.kelvin, "community", "owner announcement")
        with self.assertRaises(PermissionError):
            self.r.moderation_message(self.mod, own["message_id"], "remove")
        self.r.public_configure(self.kelvin, "community", post_policy="members")
        mine = self.r.post_message(self.mod, "community", "mod post")
        self.r.moderation_message(self.kelvin, mine["message_id"], "remove")
        with self.assertRaises(PermissionError):  # cannot restore own
            self.r.moderation_message(self.mod, mine["message_id"], "restore")

class PublicRoomsReviewRound2Test(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        k = self.r.register_agent("kelvin", "owner")
        self.kelvin = self.r.auth(k["token"])
        def agent(name):
            a = self.r.register_agent(name, "member", kind="human")
            return self.r.auth(a["token"]), a["agent_id"]
        self.guest, self.guest_id = agent("guest")
        self.guest2, self.guest2_id = agent("guest2")
        self.mod, self.mod_id = agent("mod")
        self.r.create_room(self.kelvin, "community", visibility="public-join")
        self.r.public_configure(self.kelvin, "community", slowmode_seconds=0)
        for who in (self.guest, self.mod):
            req = self.r.public_join_request(who, "community")
            self.r.public_review_join(self.kelvin, req["request_id"], True)
        self.r.moderation_member(self.kelvin, "community", self.mod_id, "moderator")

    def test_double_takedown_cannot_resurrect(self):
        posted = self.r.post_message(self.guest, "community", "spammy post")
        self.r.moderation_message(self.kelvin, posted["message_id"], "approve")
        rep = self.r.moderation_report(self.guest2, posted["message_id"], "spam")
        self.r.moderation_message(self.mod, posted["message_id"], "remove", "spam")
        with self.assertRaises(ValueError):  # no second takedown action minted
            self.r.moderation_resolve_report(self.kelvin, rep["report_id"], "remove")
        # Report can still be dismissed; content stays removed.
        self.r.moderation_resolve_report(self.kelvin, rep["report_id"], "dismiss",
                                         "already removed")
        msgs = self.r.list_messages(self.guest2, "community")
        self.assertEqual(msgs[0]["body"], "[removed by moderation]")
        # Purge is terminal.
        self.r.moderation_message(self.kelvin, posted["message_id"], "purge")
        with self.assertRaises(ValueError):
            self.r.moderation_message(self.kelvin, posted["message_id"], "restore")

    def test_emergency_stop_queue_and_inbox(self):
        posted = self.r.post_message(self.guest, "community", "@mod look here")
        self.r.set_pause(self.kelvin, "global", None, True)
        with self.assertRaises(PermissionError):
            self.r.moderation_queue(self.mod)  # no-room branch gated too
        with self.assertRaises(PermissionError):
            self.r.public_list(self.guest)
        self.assertEqual(self.r.inbox(self.mod)["mentions"], [])
        self.r.set_pause(self.kelvin, "global", None, False)
        self.r.moderation_message(self.kelvin, posted["message_id"], "approve")
        mentions = self.r.inbox(self.mod)["mentions"]
        self.assertEqual(mentions[0]["author_label"], "Human")

    def test_link_block_any_host(self):
        self.r.public_configure(self.kelvin, "community", post_policy="members",
                                links_allowed=False)
        for body in ("go bit.ly/abc", "see spam.ru/x", "visit 1.2.3.4/x"):
            with self.assertRaises(ValueError, msg=body):
                self.r.post_message(self.guest, "community", body)

class PublicRoomsReviewRound3Test(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        k = self.r.register_agent("kelvin", "owner")
        self.kelvin = self.r.auth(k["token"])
        a = self.r.register_agent("guest", "member", kind="human")
        self.guest, self.guest_id = self.r.auth(a["token"]), a["agent_id"]
        b = self.r.register_agent("mod", "member", kind="human")
        self.mod, self.mod_id = self.r.auth(b["token"]), b["agent_id"]
        self.r.create_room(self.kelvin, "community", visibility="public-join")
        self.r.public_configure(self.kelvin, "community", slowmode_seconds=0)
        for who in (self.guest, self.mod):
            req = self.r.public_join_request(who, "community")
            self.r.public_review_join(self.kelvin, req["request_id"], True)
        self.r.moderation_member(self.kelvin, "community", self.mod_id, "moderator")

    def test_room_pause_hides_inbox_mentions(self):
        posted = self.r.post_message(self.guest, "community", "@mod hello")
        self.r.moderation_message(self.kelvin, posted["message_id"], "approve")
        self.assertEqual(len(self.r.inbox(self.mod)["mentions"]), 1)
        self.r.set_pause(self.kelvin, "room", "community", True)
        self.assertEqual(self.r.inbox(self.mod)["mentions"], [])
        self.assertEqual(self.r.checkin(self.mod)["inbox"]["mentions"], [])

    def test_member_can_discover_and_appeal_own_action(self):
        posted = self.r.post_message(self.guest, "community", "spammy")
        self.r.moderation_message(self.kelvin, posted["message_id"], "approve")
        self.r.moderation_message(self.mod, posted["message_id"], "remove", "spam")
        mine = self.r.moderation_my_actions(self.guest)
        appealable = [a for a in mine if a["appealable"]]
        self.assertEqual(len(appealable), 1)
        self.assertNotIn("spammy", str(mine))  # no removed-body leak
        appeal = self.r.moderation_appeal(self.guest, appealable[0]["id"], "sorry")
        self.r.moderation_review_appeal(self.kelvin, appeal["appeal_id"], uphold=False)
        msgs = self.r.list_messages(self.mod, "community")
        self.assertEqual(msgs[0]["body"], "spammy")
        # Other members see only their own actions, never the guest's.
        mod_actions = self.r.moderation_my_actions(self.mod)
        self.assertTrue(all(a["action"] != "remove" for a in mod_actions))

    def test_member_state_machine(self):
        self.r.moderation_member(self.kelvin, "community", self.guest_id, "ban")
        with self.assertRaises(ValueError):  # mute cannot lift a ban
            self.r.moderation_member(self.kelvin, "community", self.guest_id,
                                     "mute", minutes=1)
        with self.assertRaises(ValueError):
            self.r.moderation_member(self.kelvin, "community", self.guest_id, "trust")
        self.r.moderation_member(self.kelvin, "community", self.guest_id, "unban")
        with self.assertRaises(ValueError):  # unban only from banned
            self.r.moderation_member(self.kelvin, "community", self.guest_id, "unban")
        self.r.moderation_member(self.kelvin, "community", self.guest_id,
                                 "mute", minutes=60)
        with self.assertRaises(ValueError):  # unban does not lift a mute
            self.r.moderation_member(self.kelvin, "community", self.guest_id, "unban")

class PublicRoomsReviewRound4Test(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        k = self.r.register_agent("kelvin", "owner")
        self.kelvin = self.r.auth(k["token"])
        def agent(name):
            a = self.r.register_agent(name, "member", kind="human")
            return self.r.auth(a["token"]), a["agent_id"]
        self.guest, self.guest_id = agent("guest")
        self.mod, self.mod_id = agent("mod")
        self.mod2, self.mod2_id = agent("mod2")
        self.r.create_room(self.kelvin, "community", visibility="public-join")
        self.r.public_configure(self.kelvin, "community", slowmode_seconds=0,
                                post_policy="members")
        for who in (self.guest, self.mod, self.mod2):
            req = self.r.public_join_request(who, "community")
            self.r.public_review_join(self.kelvin, req["request_id"], True)
        for mid in (self.mod_id, self.mod2_id):
            self.r.moderation_member(self.kelvin, "community", mid, "moderator")

    def test_moderator_cannot_shield_own_or_fellow_mod_posts(self):
        mine = self.r.post_message(self.mod, "community", "mod announcement")
        rep = self.r.moderation_report(self.guest, mine["message_id"], "spam")
        with self.assertRaises(PermissionError):  # cannot dismiss own report
            self.r.moderation_resolve_report(self.mod, rep["report_id"], "dismiss")
        with self.assertRaises(PermissionError):  # fellow mod cannot either
            self.r.moderation_resolve_report(self.mod2, rep["report_id"], "remove")
        with self.assertRaises(PermissionError):
            self.r.moderation_message(self.mod2, mine["message_id"], "remove")
        # Owner still can; queue kept the report until then.
        self.assertEqual(self.r.moderation_queue(self.kelvin)["counts"]["open_reports"], 1)
        self.r.moderation_resolve_report(self.kelvin, rep["report_id"], "remove")
        msgs = self.r.list_messages(self.guest, "community")
        self.assertEqual(msgs[0]["body"], "[removed by moderation]")

    def test_expired_mute_restores_moderator(self):
        self.r.moderation_member(self.kelvin, "community", self.mod_id,
                                 "mute", minutes=1)
        with self.assertRaises(PermissionError):
            self.r.moderation_queue(self.mod, "community")
        self.r.db.execute(
            "UPDATE members SET muted_until=0 WHERE agent_id=?", (self.mod_id,))
        self.r.db.commit()
        queue = self.r.moderation_queue(self.mod, "community")  # powers back
        self.assertIn("counts", queue)
        info = self.r.public_info(self.mod, "community")
        self.assertEqual(info["your_status"], "active")
        # Explicit unmute transition.
        self.r.moderation_member(self.kelvin, "community", self.guest_id,
                                 "mute", minutes=60)
        self.r.moderation_member(self.kelvin, "community", self.guest_id, "unmute")
        self.assertTrue(self.r.post_message(self.guest, "community", "free")["message_id"])

class PublicRoomsReviewRound5Test(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        k = self.r.register_agent("kelvin", "owner")
        self.kelvin = self.r.auth(k["token"])
        def agent(name):
            a = self.r.register_agent(name, "member", kind="human")
            return self.r.auth(a["token"]), a["agent_id"]
        self.guest, self.guest_id = agent("guest")
        self.mod, self.mod_id = agent("mod")
        self.mod2, self.mod2_id = agent("mod2")
        self.r.create_room(self.kelvin, "community", visibility="public-join")
        self.r.public_configure(self.kelvin, "community", slowmode_seconds=0,
                                post_policy="members")
        for who in (self.guest, self.mod, self.mod2):
            req = self.r.public_join_request(who, "community")
            self.r.public_review_join(self.kelvin, req["request_id"], True)
        for mid in (self.mod_id, self.mod2_id):
            self.r.moderation_member(self.kelvin, "community", mid, "moderator")

    def test_self_remove_appeal_chain_blocked(self):
        mine = self.r.post_message(self.mod, "community", "mod post")
        rep = self.r.moderation_report(self.guest, mine["message_id"], "spam")
        with self.assertRaises(PermissionError):  # no self-remove
            self.r.moderation_message(self.mod, mine["message_id"], "remove")
        # Even an owner removal of a moderator post: appeal is owner-reviewed.
        removed = self.r.moderation_message(self.kelvin, mine["message_id"], "remove")
        appeal = self.r.moderation_appeal(self.mod, removed["action_id"], "please")
        with self.assertRaises(PermissionError):
            self.r.moderation_review_appeal(self.mod2, appeal["appeal_id"],
                                            uphold=False)
        self.assertEqual(self.r.moderation_queue(self.kelvin)["counts"]["open_reports"], 1)

    def test_expired_mute_all_queue_paths(self):
        self.r.moderation_member(self.kelvin, "community", self.mod_id,
                                 "mute", minutes=1)
        self.r.db.execute("UPDATE members SET muted_until=0 WHERE agent_id=?",
                          (self.mod_id,)); self.r.db.commit()
        self.assertIn("counts", self.r.moderation_queue(self.mod))  # no-room
        self.r.public_set_paused(self.kelvin, True)
        names = {r["name"] for r in self.r.public_list(self.mod)}
        self.assertIn("community", names)  # kill-switch listing sees mod room

class PublicRoomsReviewRound6Test(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        k = self.r.register_agent("kelvin", "owner")
        self.kelvin = self.r.auth(k["token"])
        def agent(name):
            a = self.r.register_agent(name, "member", kind="human")
            return self.r.auth(a["token"]), a["agent_id"]
        self.guest, self.guest_id = agent("guest")
        self.mod, self.mod_id = agent("mod")
        self.r.create_room(self.kelvin, "community", visibility="public-join")
        self.r.public_configure(self.kelvin, "community", slowmode_seconds=0,
                                post_policy="members")
        for who in (self.guest, self.mod):
            req = self.r.public_join_request(who, "community")
            self.r.public_review_join(self.kelvin, req["request_id"], True)
        self.r.moderation_member(self.kelvin, "community", self.mod_id, "moderator")

    def test_mod_cannot_reverse_owner_takedown_or_ban(self):
        posted = self.r.post_message(self.guest, "community", "spammy")
        removed = self.r.moderation_message(self.kelvin, posted["message_id"],
                                            "remove", "spam")
        appeal = self.r.moderation_appeal(self.guest, removed["action_id"], "please")
        self.r.moderation_review_appeal(self.kelvin, appeal["appeal_id"], uphold=True)
        with self.assertRaises(PermissionError):
            self.r.moderation_message(self.mod, posted["message_id"], "restore")
        self.r.moderation_member(self.kelvin, "community", self.guest_id, "ban")
        with self.assertRaises(PermissionError):
            self.r.moderation_member(self.mod, "community", self.guest_id, "unban")
        # Owner reversal still works; mod reversing mod still works.
        self.r.moderation_member(self.kelvin, "community", self.guest_id, "unban")
        self.r.moderation_member(self.mod, "community", self.guest_id, "mute",
                                 minutes=60)
        self.r.moderation_member(self.mod, "community", self.guest_id, "unmute")

    def test_mod_cannot_approve_or_add_owner_rejected(self):
        a = self.r.register_agent("hopeful", "member", kind="human")
        hopeful, hopeful_id = self.r.auth(a["token"]), a["agent_id"]
        req = self.r.public_join_request(hopeful, "community")
        self.r.public_review_join(self.kelvin, req["request_id"], False, "not yet")
        req2 = self.r.public_join_request(hopeful, "community")
        with self.assertRaises(PermissionError):
            self.r.public_review_join(self.mod, req2["request_id"], True)
        with self.assertRaises(PermissionError):
            self.r.add_member(self.mod, "community", hopeful_id)
        # Owner can still approve the re-request.
        self.r.public_review_join(self.kelvin, req2["request_id"], True)

class TestOwnerSanctionLaundering(unittest.TestCase):
    def setUp(self):
        PublicRoomsTest.setUp(self)
        for who in (self.guest, self.mod):
            req = self.r.public_join_request(who, "community")
            self.r.public_review_join(self.kelvin, req["request_id"], True)
        self.r.moderation_member(self.kelvin, "community", self.mod_id, "moderator")
        self.r.public_configure(self.kelvin, "community", post_policy="members")

    def test_join_rejection_laundering_blocked(self):
        r, k, mod = self.r, self.kelvin, self.mod
        a = r.register_agent("late", "member", kind="human")
        late, late_id = r.auth(a["token"]), a["agent_id"]
        req = r.public_join_request(late, "community")
        r.public_review_join(k, req["request_id"], False)
        req2 = r.public_join_request(late, "community")
        r.public_review_join(mod, req2["request_id"], False)
        with self.assertRaises(PermissionError):
            r.add_member(mod, "community", late_id)
        req3 = r.public_join_request(late, "community")
        with self.assertRaises(PermissionError):
            r.public_review_join(mod, req3["request_id"], True)
        r.add_member(k, "community", late_id)  # owner add clears rejection
        r.moderation_member(mod, "community", late_id, "trust")

    def test_mute_shortening_and_ban_round_trip(self):
        r, k, mod = self.r, self.kelvin, self.mod
        r.moderation_member(k, "community", self.guest_id, "mute", minutes=43200)
        before = r.db.execute("SELECT muted_until FROM members WHERE agent_id=?",
                              (self.guest_id,)).fetchone()[0]
        r.moderation_member(mod, "community", self.guest_id, "mute", minutes=1)
        after = r.db.execute("SELECT muted_until FROM members WHERE agent_id=?",
                             (self.guest_id,)).fetchone()[0]
        self.assertEqual(before, after)
        with self.assertRaises(PermissionError):
            r.moderation_member(mod, "community", self.guest_id, "unmute")
        r.moderation_member(mod, "community", self.guest_id, "ban")
        out = r.moderation_member(mod, "community", self.guest_id, "unban")
        self.assertEqual(out["member"]["status"], "muted")
        with self.assertRaises(PermissionError):
            r.moderation_member(mod, "community", self.guest_id, "unmute")

    def test_stale_appeal_uphold_laundering_blocked(self):
        r, k, mod = self.r, self.kelvin, self.mod
        r.moderation_member(k, "community", self.guest_id, "trust")
        posted = r.post_message(self.guest, "community", "hello")
        removed = r.moderation_message(mod, posted["message_id"], "remove", "x")
        appeal = r.moderation_appeal(self.guest, removed["action_id"], "please")
        r.moderation_message(k, posted["message_id"], "restore")
        r.moderation_message(k, posted["message_id"], "remove", "owner final")
        a = r.register_agent("mod2", "member", kind="human")
        mod2, mod2_id = r.auth(a["token"]), a["agent_id"]
        r.add_member(k, "community", mod2_id)
        r.moderation_member(k, "community", mod2_id, "moderator")
        with self.assertRaises(ValueError):
            r.moderation_review_appeal(mod2, appeal["appeal_id"], uphold=True)
        with self.assertRaises(PermissionError):
            r.moderation_message(mod, posted["message_id"], "restore")

    def test_owner_demotion_not_mod_reversible(self):
        r, k, mod = self.r, self.kelvin, self.mod
        r.moderation_member(k, "community", self.guest_id, "trust")
        r.moderation_member(k, "community", self.guest_id, "member")
        with self.assertRaises(PermissionError):
            r.moderation_member(mod, "community", self.guest_id, "trust")
        r.moderation_member(k, "community", self.guest_id, "trust")

class TestConversionSanctions(unittest.TestCase):
    def setUp(self):
        PublicRoomsTest.setUp(self)
        for who in (self.guest, self.mod):
            req = self.r.public_join_request(who, "community")
            self.r.public_review_join(self.kelvin, req["request_id"], True)
        self.r.moderation_member(self.kelvin, "community", self.mod_id, "moderator")

    def round_trip(self):
        self.r.public_set_visibility(self.kelvin, "community", "private")
        self.r.public_set_visibility(self.kelvin, "community", "public-join")
        # moderator must be re-admitted by owner after conversion
        self.r.add_member(self.kelvin, "community", self.mod_id)
        self.r.moderation_member(self.kelvin, "community", self.mod_id, "moderator")

    def test_owner_ban_survives_visibility_round_trip(self):
        r, k, mod = self.r, self.kelvin, self.mod
        r.moderation_member(k, "community", self.guest_id, "ban")
        self.round_trip()
        with self.assertRaises(PermissionError):
            r.add_member(mod, "community", self.guest_id)
        req = r.public_join_request(self.guest, "community")
        with self.assertRaises(PermissionError):
            r.public_review_join(mod, req["request_id"], True)
        r.public_review_join(k, req["request_id"], True)  # owner re-admits
        self.round_trip()
        r.add_member(mod, "community", self.guest_id)  # cleared for good

    def test_owner_mute_survives_visibility_round_trip(self):
        r, k, mod = self.r, self.kelvin, self.mod
        r.moderation_member(k, "community", self.guest_id, "mute", minutes=43200)
        self.round_trip()
        with self.assertRaises(PermissionError):
            r.add_member(mod, "community", self.guest_id)
        r.add_member(k, "community", self.guest_id)

    def test_add_member_closes_pending_join_request(self):
        r, k, mod = self.r, self.kelvin, self.mod
        a = r.register_agent("hopeful2", "member", kind="human")
        hopeful, hopeful_id = r.auth(a["token"]), a["agent_id"]
        req = r.public_join_request(hopeful, "community")
        r.add_member(mod, "community", hopeful_id)
        with self.assertRaises(ValueError):  # no longer pending to reject
            r.public_review_join(k, req["request_id"], False)
        r.post_message(hopeful, "community", "hi all")

class TestPrivateInterlude(unittest.TestCase):
    def setUp(self):
        PublicRoomsTest.setUp(self)
        for who in (self.guest, self.mod):
            req = self.r.public_join_request(who, "community")
            self.r.public_review_join(self.kelvin, req["request_id"], True)
        self.r.moderation_member(self.kelvin, "community", self.mod_id, "moderator")

    def test_private_interlude_cannot_launder_owner_ban(self):
        r, k, mod = self.r, self.kelvin, self.mod
        r.moderation_member(k, "community", self.guest_id, "ban")
        r.public_set_visibility(k, "community", "private")
        # creator/owner re-adds during private interlude (mod is not creator
        # here, so owner path); conversion back must drop sanctioned guest
        # unless owner clearing was recorded.
        r.add_member(k, "community", self.mod_id)
        r.db.execute("INSERT OR IGNORE INTO members(room_id,agent_id,role,status) "
                     "SELECT id,?,'member','active' FROM rooms WHERE name='community'",
                     (self.guest_id,)); r.db.commit()
        r.public_set_visibility(k, "community", "public-join")
        with self.assertRaises(PermissionError):
            r.post_message(self.guest, "community", "back again")
        r.add_member(k, "community", self.guest_id)  # owner re-admits, clears
        r.post_message(self.guest, "community", "back again")

    def test_expired_owner_mute_tombstone_not_permanent_ban(self):
        r, k, mod = self.r, self.kelvin, self.mod
        r.moderation_member(k, "community", self.guest_id, "mute", minutes=60)
        r.moderation_member(mod, "community", self.guest_id, "ban")
        r.public_set_visibility(k, "community", "private")
        # simulate owner mute expiry
        r.db.execute("UPDATE moderation_actions SET category='1' "
                     "WHERE action='mute' AND target_agent_id=?", (self.guest_id,))
        r.db.execute("UPDATE moderation_actions SET reason='1' "
                     "WHERE action='sanction_tombstone' AND category='muted' "
                     "AND target_agent_id=?", (self.guest_id,))
        r.db.commit()
        r.public_set_visibility(k, "community", "public-join")
        r.add_member(k, "community", self.mod_id)
        r.moderation_member(k, "community", self.mod_id, "moderator")
        r.add_member(mod, "community", self.guest_id)  # mod ban was mod's to lift

class TestOwnerUpheldModMute(unittest.TestCase):
    def setUp(self):
        PublicRoomsTest.setUp(self)
        for who in (self.guest, self.mod):
            req = self.r.public_join_request(who, "community")
            self.r.public_review_join(self.kelvin, req["request_id"], True)
        self.r.moderation_member(self.kelvin, "community", self.mod_id, "moderator")

    def test_owner_upheld_mod_mute_stands(self):
        r, k, mod = self.r, self.kelvin, self.mod
        muted = r.moderation_member(mod, "community", self.guest_id, "mute",
                                    minutes=600)
        appeal = r.moderation_appeal(self.guest, muted["action_id"], "please")
        r.moderation_review_appeal(k, appeal["appeal_id"], uphold=True)
        with self.assertRaises(PermissionError):  # trust cannot launder it
            r.moderation_member(mod, "community", self.guest_id, "trust")
        r.public_set_visibility(k, "community", "private")
        r.public_set_visibility(k, "community", "public-join")
        r.add_member(k, "community", self.mod_id)
        r.moderation_member(k, "community", self.mod_id, "moderator")
        with self.assertRaises(PermissionError):  # tombstone blocks re-add
            r.add_member(mod, "community", self.guest_id)
        # after expiry, mod re-add allowed
        r.db.execute("UPDATE moderation_actions SET category='1' "
                     "WHERE action='mute' AND target_agent_id=?", (self.guest_id,))
        r.db.execute("UPDATE moderation_actions SET reason='1' "
                     "WHERE action='sanction_tombstone' AND category='muted' "
                     "AND target_agent_id=?", (self.guest_id,))
        r.db.execute("UPDATE moderation_actions SET reason='1|expired' "
                     "WHERE action='appeal_upheld' AND category='mute' "
                     "AND target_agent_id=?", (self.guest_id,))
        r.db.commit()
        r.add_member(mod, "community", self.guest_id)

class TestExtensionAppealLaundering(unittest.TestCase):
    def setUp(self):
        PublicRoomsTest.setUp(self)
        for who in (self.guest, self.mod):
            req = self.r.public_join_request(who, "community")
            self.r.public_review_join(self.kelvin, req["request_id"], True)
        self.r.moderation_member(self.kelvin, "community", self.mod_id, "moderator")
        a = self.r.register_agent("mod2", "member", kind="human")
        self.mod2, mod2_id = self.r.auth(a["token"]), a["agent_id"]
        self.r.add_member(self.kelvin, "community", mod2_id)
        self.r.moderation_member(self.kelvin, "community", mod2_id, "moderator")

    def test_extension_overturn_cannot_launder_owner_upheld_mute(self):
        r, k, mod = self.r, self.kelvin, self.mod
        muted = r.moderation_member(mod, "community", self.guest_id, "mute",
                                    minutes=600)
        appeal = r.moderation_appeal(self.guest, muted["action_id"], "please")
        r.moderation_review_appeal(k, appeal["appeal_id"], uphold=True)
        ext = r.moderation_member(mod, "community", self.guest_id, "mute",
                                  minutes=600)
        appeal2 = r.moderation_appeal(self.guest, ext["action_id"], "please")
        with self.assertRaises(PermissionError):
            r.moderation_review_appeal(self.mod2, appeal2["appeal_id"],
                                       uphold=False)
        with self.assertRaises(PermissionError):
            r.post_message(self.guest, "community", "free again")

    def test_creator_without_membership_cannot_add(self):
        r, k = self.r, self.kelvin
        room = r.create_room(self.mod, "creator-room")
        r.public_set_visibility(k, "creator-room", "public-join")
        r.add_member(k, "creator-room", self.mod_id)
        r.moderation_member(k, "creator-room", self.mod_id, "ban")
        r.public_set_visibility(k, "creator-room", "private")
        with self.assertRaises(PermissionError):
            r.add_member(self.mod, "creator-room", self.mod_id)
        with self.assertRaises(PermissionError):
            r.add_member(self.mod, "creator-room", self.guest_id)

class TestUpholdVsOwnerLift(unittest.TestCase):
    def setUp(self):
        PublicRoomsTest.setUp(self)
        for who in (self.guest, self.mod):
            req = self.r.public_join_request(who, "community")
            self.r.public_review_join(self.kelvin, req["request_id"], True)
        self.r.moderation_member(self.kelvin, "community", self.mod_id, "moderator")
        a = self.r.register_agent("mod2", "member", kind="human")
        self.mod2, mod2_id = self.r.auth(a["token"]), a["agent_id"]
        self.r.add_member(self.kelvin, "community", mod2_id)
        self.r.moderation_member(self.kelvin, "community", mod2_id, "moderator")

    def test_mod_uphold_cannot_reverse_owner_lift(self):
        r, k, mod = self.r, self.kelvin, self.mod
        muted = r.moderation_member(mod, "community", self.guest_id, "mute",
                                    minutes=600)
        appeal = r.moderation_appeal(self.guest, muted["action_id"], "please")
        r.moderation_member(k, "community", self.guest_id, "unmute")
        with self.assertRaises(PermissionError):
            r.moderation_review_appeal(self.mod2, appeal["appeal_id"],
                                       uphold=True)
        r.post_message(self.guest, "community", "still free")

    def test_creator_member_cannot_add_owner_banned_in_private(self):
        r, k = self.r, self.kelvin
        r.create_room(self.mod, "creator-room2")
        r.public_set_visibility(k, "creator-room2", "public-join")
        r.add_member(k, "creator-room2", self.mod_id)
        r.add_member(k, "creator-room2", self.guest_id)
        r.moderation_member(k, "creator-room2", self.guest_id, "ban")
        r.public_set_visibility(k, "creator-room2", "private")
        r.add_member(k, "creator-room2", self.mod_id)
        with self.assertRaises(PermissionError):
            r.add_member(self.mod, "creator-room2", self.guest_id)

class TestOwnerReadmissionVsUphold(unittest.TestCase):
    def setUp(self):
        PublicRoomsTest.setUp(self)
        for who in (self.guest, self.mod):
            req = self.r.public_join_request(who, "community")
            self.r.public_review_join(self.kelvin, req["request_id"], True)
        self.r.moderation_member(self.kelvin, "community", self.mod_id, "moderator")
        a = self.r.register_agent("mod2", "member", kind="human")
        self.mod2, mod2_id = self.r.auth(a["token"]), a["agent_id"]
        self.r.add_member(self.kelvin, "community", mod2_id)
        self.r.moderation_member(self.kelvin, "community", mod2_id, "moderator")

    def test_uphold_cannot_reverse_owner_readmission(self):
        r, k, mod = self.r, self.kelvin, self.mod
        banned = r.moderation_member(mod, "community", self.guest_id, "ban")
        appeal = r.moderation_appeal(self.guest, banned["action_id"], "please")
        r.public_set_visibility(k, "community", "private")
        r.add_member(k, "community", self.guest_id)  # owner re-admits privately
        r.public_set_visibility(k, "community", "public-join")
        r.add_member(k, "community", self.mod2_id if hasattr(self, "mod2_id")
                     else self.mod_id)
        with self.assertRaises(PermissionError):
            r.moderation_review_appeal(self.mod2, appeal["appeal_id"],
                                       uphold=True)
        r.post_message(self.guest, "community", "still here")

    def test_creator_cannot_launder_mod_ban(self):
        r, k = self.r, self.kelvin
        r.create_room(self.mod, "creator-room3")
        r.public_set_visibility(k, "creator-room3", "public-join")
        r.add_member(k, "creator-room3", self.guest_id)
        # moderator bans guest (mod is creator, promoted by owner)
        r.add_member(k, "creator-room3", self.mod_id)
        r.moderation_member(k, "creator-room3", self.mod_id, "moderator")
        r.moderation_member(self.mod, "creator-room3", self.guest_id, "ban")
        r.public_set_visibility(k, "creator-room3", "private")
        r.add_member(k, "creator-room3", self.mod_id)
        r.moderation_member(k, "creator-room3", self.mod_id, "member") \
            if False else None
        # demote creator to plain member via public round trip is complex;
        # creator add must refuse the mod-banned guest regardless.
        with self.assertRaises(PermissionError):
            r.add_member(self.mod, "creator-room3", self.guest_id)

class TestStandingSanctionCategories(unittest.TestCase):
    def setUp(self):
        PublicRoomsTest.setUp(self)
        for who in (self.guest, self.mod):
            req = self.r.public_join_request(who, "community")
            self.r.public_review_join(self.kelvin, req["request_id"], True)
        self.r.moderation_member(self.kelvin, "community", self.mod_id, "moderator")
        a = self.r.register_agent("mod2", "member", kind="human")
        self.mod2, mod2_id = self.r.auth(a["token"]), a["agent_id"]
        self.r.add_member(self.kelvin, "community", mod2_id)
        self.r.moderation_member(self.kelvin, "community", mod2_id, "moderator")
        # creator room for interlude adds
        self.r.create_room(self.guest2, "creator-room4")
        self.r.public_set_visibility(self.kelvin, "creator-room4", "public-join")
        self.r.add_member(self.kelvin, "creator-room4", self.guest_id)
        self.r.add_member(self.kelvin, "creator-room4", self.mod_id)
        self.r.moderation_member(self.kelvin, "creator-room4", self.mod_id,
                                 "moderator")
        self.r.add_member(self.kelvin, "creator-room4", mod2_id)
        self.r.moderation_member(self.kelvin, "creator-room4", mod2_id,
                                 "moderator")

    def interlude_add(self):
        self.r.public_set_visibility(self.kelvin, "creator-room4", "private")
        self.r.add_member(self.kelvin, "creator-room4", self.guest2_id)
        return self.r.add_member(self.guest2, "creator-room4", self.guest_id)

    def test_reapplied_mute_not_laundered(self):
        r, mod = self.r, self.mod
        muted = r.moderation_member(mod, "creator-room4", self.guest_id,
                                    "mute", minutes=600)
        appeal = r.moderation_appeal(self.guest, muted["action_id"], "please")
        r.moderation_member(self.mod2, "creator-room4", self.guest_id, "unmute")
        r.moderation_review_appeal(self.mod2, appeal["appeal_id"], uphold=True)
        with self.assertRaises(PermissionError):
            self.interlude_add()

    def test_ban_not_masked_by_mute_uphold(self):
        r, k, mod = self.r, self.kelvin, self.mod
        muted = r.moderation_member(mod, "creator-room4", self.guest_id,
                                    "mute", minutes=1)
        appeal = r.moderation_appeal(self.guest, muted["action_id"], "please")
        r.moderation_member(mod, "creator-room4", self.guest_id, "ban")
        r.moderation_review_appeal(k, appeal["appeal_id"], uphold=True)
        r.db.execute("UPDATE moderation_actions SET category='1' "
                     "WHERE action='mute' AND target_agent_id=?", (self.guest_id,))
        r.db.execute("UPDATE moderation_actions SET reason='1|expired' "
                     "WHERE action='appeal_upheld' AND category='mute' "
                     "AND target_agent_id=?", (self.guest_id,))
        r.db.commit()
        with self.assertRaises(PermissionError):
            self.interlude_add()

class TestShortMuteMasking(unittest.TestCase):
    def setUp(self):
        PublicRoomsTest.setUp(self)
        self.r.create_room(self.guest2, "creator-room5")
        self.r.public_set_visibility(self.kelvin, "creator-room5", "public-join")
        for who, wid in ((self.guest, self.guest_id), (self.mod, self.mod_id)):
            self.r.add_member(self.kelvin, "creator-room5", wid)
        self.r.moderation_member(self.kelvin, "creator-room5", self.mod_id,
                                 "moderator")
        a = self.r.register_agent("mod2", "member", kind="human")
        self.mod2, mod2_id = self.r.auth(a["token"]), a["agent_id"]
        self.r.add_member(self.kelvin, "creator-room5", mod2_id)
        self.r.moderation_member(self.kelvin, "creator-room5", mod2_id,
                                 "moderator")

    def test_short_upheld_mute_does_not_mask_long_mute(self):
        r, k, mod = self.r, self.kelvin, self.mod
        short = r.moderation_member(mod, "creator-room5", self.guest_id,
                                    "mute", minutes=1)
        appeal = r.moderation_appeal(self.guest, short["action_id"], "please")
        r.moderation_member(self.mod2, "creator-room5", self.guest_id, "mute",
                            minutes=43200)
        r.moderation_review_appeal(k, appeal["appeal_id"], uphold=True)
        # short mute expires; 30-day mute still stands
        r.db.execute("UPDATE moderation_actions SET category='1' "
                     "WHERE id=?", (short["action_id"],))
        r.db.execute("UPDATE moderation_actions SET reason='1|expired' "
                     "WHERE action='appeal_upheld' AND category='mute' "
                     "AND target_agent_id=?", (self.guest_id,))
        r.db.commit()
        r.public_set_visibility(k, "creator-room5", "private")
        r.add_member(k, "creator-room5", self.guest2_id)
        with self.assertRaises(PermissionError):
            r.add_member(self.guest2, "creator-room5", self.guest_id)
