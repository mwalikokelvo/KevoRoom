import unittest

from kevoroom.core import Room
from kevoroom.human_gate import (answer, ask, list_asks, record_review,
                                 resolve_escalation, review_status,
                                 withdraw)
from kevoroom.prompting import GATE_TEMPLATE as GATE
from kevoroom.server import dispatch

A, B, C, D = "a" * 40, "b" * 40, "c" * 40, "d" * 40


class HumanGateTest(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        self.owner_reg = self.room.register_agent("owner", "owner")
        self.owner = self.room.auth(self.owner_reg["token"])
        self.bot = self.room.register_agent(
            "builder", "builder", ["read", "post", "claim", "verify"])
        self.builder = self.room.auth(self.bot["token"])
        self.rev = self.room.register_agent(
            "reviewer", "reviewer", ["read", "post", "verify"])
        self.reviewer = self.room.auth(self.rev["token"])
        self.room.create_room(self.owner, "ops")
        self.room.add_member(self.owner, "ops", self.bot["agent_id"])
        self.room.add_member(self.owner, "ops", self.rev["agent_id"])

    def test_one_pending_per_workstream_and_withdraw_frees_slot(self):
        first = ask(self.room, self.builder, "ops", "books",
                    "Ship the reader slice?", "Yes", ["yes", "no"])
        with self.assertRaisesRegex(ValueError, "one pending"):
            ask(self.room, self.reviewer, "ops", "books",
                "Another question?")
        # A different workstream is a different slot.
        ask(self.room, self.builder, "ops", "spanish", "Ship audio?")
        # Only the asker (or a human) withdraws.
        with self.assertRaises(PermissionError):
            withdraw(self.room, self.reviewer, first["id"])
        out = withdraw(self.room, self.builder, first["id"])
        self.assertEqual(out["state"], "withdrawn")
        again = ask(self.room, self.builder, "ops", "books",
                    "Ship it after the fix?", "Yes", ["yes", "no"])
        self.assertEqual(again["state"], "pending")
        pending = list_asks(self.room, self.owner, "ops", "pending")
        self.assertEqual(len(pending), 2)

    def test_answer_is_human_only_and_is_not_action(self):
        tid = self.room.create_task(self.builder, "ops", "Reader slice",
                                    gate=GATE)["task_id"]
        a = ask(self.room, self.builder, "ops", "books",
                "Ship the reader slice?", "Yes", ["yes", "no"])
        with self.assertRaisesRegex(PermissionError, "human-only"):
            answer(self.room, self.builder, a["id"], "yes")
        with self.assertRaisesRegex(ValueError, "must be one of"):
            answer(self.room, self.owner, a["id"], "maybe")
        out = answer(self.room, self.owner, a["id"], "yes")
        self.assertEqual(out["state"], "answered")
        self.assertFalse(out["action_executed"])
        # Answer != action: the task did not move.
        task = [t for t in self.room.list_tasks(self.owner, "ops")
                if t["id"] == tid][0]
        self.assertEqual(task["status"], "Queued")
        with self.assertRaisesRegex(ValueError, "immutable"):
            answer(self.room, self.owner, a["id"], "no")
        with self.assertRaisesRegex(ValueError, "only pending"):
            withdraw(self.room, self.owner, a["id"])

    def test_review_pass_bound_to_exact_sha(self):
        record_review(self.room, self.reviewer, "ops", "books", A, "pass")
        bound = review_status(self.room, self.owner, "ops", "books", A)
        self.assertTrue(bound["counts_as_approved"])
        moved = review_status(self.room, self.owner, "ops", "books", B)
        self.assertFalse(moved["counts_as_approved"])
        self.assertFalse(moved["reviewed_current_head"])
        self.assertEqual(moved["stale_pass_heads"], [A])
        with self.assertRaises(ValueError):
            record_review(self.room, self.reviewer, "ops", "books",
                          "not-a-sha", "pass")

    def test_three_heads_escalate_and_human_clears(self):
        r1 = record_review(self.room, self.reviewer, "ops", "books",
                           A, "changes")
        # Re-reviewing the same head does not inflate the count.
        r1b = record_review(self.room, self.reviewer, "ops", "books",
                            A, "changes")
        self.assertEqual(r1b["distinct_heads"], 1)
        self.assertFalse(r1["escalated"])
        record_review(self.room, self.reviewer, "ops", "books",
                      B, "changes")
        r3 = record_review(self.room, self.reviewer, "ops", "books",
                           C, "changes")
        self.assertTrue(r3["escalated"])
        self.assertEqual(r3["distinct_heads"], 3)
        # Escalation surfaced as the one pending ask.
        pending = list_asks(self.room, self.owner, "ops", "pending")
        self.assertEqual([p["id"] for p in pending], [r3["ask_id"]])
        # The escalation ask cannot be hidden by an agent withdraw.
        with self.assertRaisesRegex(PermissionError, "cannot hide"):
            withdraw(self.room, self.reviewer, r3["ask_id"])
        # No fourth review round while escalated.
        with self.assertRaisesRegex(ValueError, "escalated"):
            record_review(self.room, self.reviewer, "ops", "books",
                          D, "changes")
        # Clearing is human-only and is not approval.
        with self.assertRaisesRegex(PermissionError, "human-only"):
            resolve_escalation(self.room, self.reviewer, "ops", "books")
        out = resolve_escalation(self.room, self.owner, "ops", "books",
                                 "change approach")
        self.assertEqual(out["state"], "open")
        self.assertEqual(out["epoch"], 2)
        self.assertFalse(out["action_executed"])
        status = review_status(self.room, self.owner, "ops", "books", C)
        self.assertEqual(status["distinct_heads"], 0)
        self.assertFalse(status["counts_as_approved"])

    def test_pass_on_third_head_does_not_escalate(self):
        record_review(self.room, self.reviewer, "ops", "spanish",
                      A, "changes")
        record_review(self.room, self.reviewer, "ops", "spanish",
                      B, "changes")
        r3 = record_review(self.room, self.reviewer, "ops", "spanish",
                           C, "pass")
        self.assertFalse(r3["escalated"])
        self.assertTrue(review_status(
            self.room, self.owner, "ops", "spanish", C)
            ["counts_as_approved"])

    def test_escalation_reuses_pending_ask_and_dispatch(self):
        a = ask(self.room, self.builder, "ops", "books",
                "Which cover?", "", ["green", "gold"])
        for sha in (A, B, C):
            out = record_review(self.room, self.reviewer, "ops",
                                "books", sha, "changes")
        self.assertTrue(out["escalated"])
        self.assertEqual(out["ask_id"], a["id"])  # no pile-on
        via = dispatch(self.room, self.owner_reg["token"],
                       "decision_answer",
                       {"ask_id": a["id"], "answer": "green"})
        self.assertEqual(via["state"], "answered")
        status = dispatch(self.room, self.bot["token"], "review_status",
                          {"room": "ops", "workstream": "books",
                           "current_head_sha": C})
        self.assertEqual(status["state"], "escalated")

    def test_public_room_refused(self):
        self.room.create_room(self.owner, "pub", visibility="public-read")
        with self.assertRaises(PermissionError):
            ask(self.room, self.owner, "pub", "books", "Ship?")


if __name__ == "__main__":
    unittest.main()
