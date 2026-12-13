import time
import unittest

from kevoroom.activity import parse_ask
from kevoroom.core import Room
from kevoroom.server import dispatch
from kevoroom.work import INTERFACES
from kevoroom.prompting import GATE_TEMPLATE as GATE


class WorkObjectsTest(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        self.owner = self.room.register_agent("kelvin", "owner")
        self.kelvin = self.room.auth(self.owner["token"])
        self.bot = self.room.register_agent("codex", "builder",
                                            ["read", "post", "claim"])
        self.codex = self.room.auth(self.bot["token"])
        self.other = self.room.register_agent("grok", "lane", ["read", "post"])
        self.grok = self.room.auth(self.other["token"])
        self.room.create_room(self.kelvin, "ops")
        self.room.add_member(self.kelvin, "ops", self.bot["agent_id"])
        self.task = self.room.create_task(
            self.codex, "ops", "Build the thing", "KevoRoom", gate=GATE)["task_id"]
        self.room.claim_task(self.codex, self.task)
        self.decision = self.room.request_decision(
            self.codex, "ops", "Ship the thing?", "Yes")["decision_id"]

    def test_conversation_links_task_decision_pr_and_drawer(self):
        conv = dispatch(self.room, self.bot["token"], "create_conversation", {
            "room": "ops", "title": "Build thread", "task_id": self.task,
            "decision_id": self.decision, "pr_ref": "mwalikokelvo/KevoRoom#13"})
        self.assertEqual(conv["urgency_label"], "needs-kelvin")
        self.assertEqual(conv["pr_ref"], "mwalikokelvo/KevoRoom#13")
        self.room.post_conversation(self.codex, conv["id"], "Working on it.")
        run = self.room.start_run(self.codex, conv["id"], "writing tests")
        self.room.update_run(self.codex, run["run_id"], "working", "running CI")
        drawer = self.room.get_conversation(self.kelvin, conv["id"])
        self.assertEqual(drawer["messages"][0]["body"], "Working on it.")
        self.assertEqual(drawer["current_step"], "running CI")
        self.assertEqual(drawer["decision"]["question"], "Ship the thing?")
        self.assertEqual(drawer["task"]["title"], "Build the thing")
        listed = self.room.list_conversations(self.kelvin)
        self.assertEqual(listed[0]["id"], conv["id"])  # urgency first
        self.assertTrue(listed[0]["unread"])
        self.room.mark_conversation_read(self.kelvin, conv["id"])
        self.assertFalse(self.room.list_conversations(self.kelvin)[0]["unread"])
        # Non-participant member-less agent cannot read the drawer.
        with self.assertRaises(PermissionError):
            self.room.get_conversation(self.grok, conv["id"])
        # Cross-room / bad PR links refused.
        with self.assertRaises(ValueError):
            self.room.create_conversation(
                self.kelvin, "ops", "bad", pr_ref="https://evil.example/x")
        d = self.room.dashboard(self.kelvin)
        self.assertEqual(d["interfaces"], list(INTERFACES))
        self.assertEqual(d["counts"]["needs_kelvin_conversations"], 1)
        act = [i for i in d["activity"] if i["id"] == self.task][0]
        self.assertEqual(act["conversation_id"], conv["id"])
        self.assertEqual(act["current_step"], "running CI")

    def test_run_blocked_notifies_owner_and_inbox(self):
        conv = self.room.create_conversation(self.codex, "ops", "Run thread")
        run = self.room.start_run(self.codex, conv["id"], "step one")
        self.room.update_run(self.codex, run["run_id"], "blocked", "CI red")
        notes = self.room.list_notifications(self.kelvin, unread_only=True)
        self.assertTrue(any(n["kind"] == "run_blocked" for n in notes))
        self.assertTrue(any(n["kind"] == "decision" for n in notes))
        inbox = self.room.inbox(self.kelvin)
        self.assertTrue(inbox["notifications"])
        self.room.mark_notification_read(self.kelvin)
        self.assertEqual(self.room.list_notifications(self.kelvin, True), [])
        with self.assertRaises(PermissionError):
            self.room.update_run(self.grok, run["run_id"], "done")

    def test_routines_ask_before_and_direct_and_tick(self):
        ask = self.room.create_routine(
            self.kelvin, "Morning check", "ops", "codex",
            "Check the queue", 1440, ask_before_run=True)
        self.assertGreater(ask["next_run"], int(time.time()))
        out = self.room.run_routine(self.kelvin, ask["id"])
        self.assertTrue(out["asked"])
        self.assertIn("decision_id", out)
        direct = self.room.create_routine(
            self.kelvin, "Hourly sweep", "ops", "codex", "Sweep lanes", 60)
        out = self.room.run_routine(self.kelvin, direct["id"])
        self.assertFalse(out["asked"])
        self.assertIn("task_id", out)
        # Tick runs due routines once and advances next_run.
        self.room.db.execute(
            "UPDATE routines SET next_run=? WHERE id=?",
            (int(time.time()) - 10, direct["id"]))
        self.room.db.commit()
        tick = self.room.routines_tick(self.kelvin)
        self.assertEqual(len(tick["ran"]), 1)
        again = self.room.routines_tick(self.kelvin)
        self.assertEqual(again["ran"], [])
        with self.assertRaises(PermissionError):
            self.room.create_routine(self.codex, "x", "ops", "codex", "y", 60)
        with self.assertRaises(ValueError):
            self.room.create_routine(self.kelvin, "x", "ops", "codex", "y", 5)

    def test_ask_commands_confirm_ambiguous_and_summary(self):
        summary = self.room.ask_command(self.kelvin, "summarise waiting")
        self.assertEqual(summary["action"], "summary")
        self.assertEqual(self.room.ask_command(
            self.kelvin, "switch mission control")["interface"], "mission")
        for said, want in (("switch table", "table"), ("switch planets", "table"),
                           ("switch steward", "mission")):
            self.assertEqual(self.room.ask_command(
                self.kelvin, said)["interface"], want)
        preview = self.room.ask_command(self.kelvin, "approve ship the thing")
        self.assertTrue(preview["needs_confirm"])
        row = self.room.db.execute(
            "SELECT outcome FROM decisions WHERE id=?",
            (self.decision,)).fetchone()
        self.assertIsNone(row[0])  # preview changed nothing
        done = self.room.ask_command(
            self.kelvin, "approve ship the thing", confirm=True)
        self.assertTrue(done["done"])
        # Ambiguous assign refused; unique assign works with confirm.
        self.room.create_task(self.codex, "ops", "Sweep alpha", "AnF", gate=GATE)
        self.room.create_task(self.codex, "ops", "Sweep beta", "AnF", gate=GATE)
        with self.assertRaises(ValueError):
            self.room.ask_command(self.kelvin, "assign sweep to codex",
                                  confirm=True, gate=GATE)
        out = self.room.ask_command(
            self.kelvin, "assign sweep alpha to codex", confirm=True, gate=GATE)
        self.assertTrue(out["done"])
        nudge = self.room.ask_command(self.kelvin, "nudge codex", confirm=True)
        self.assertIn("UNVERIFIED", nudge["preview"])
        with self.assertRaises(PermissionError):
            self.room.ask_command(self.codex, "summarise waiting")
        with self.assertRaises(ValueError):
            self.room.ask_command(self.kelvin, "delete everything")

    def test_saved_view_pin_default_and_age_filter(self):
        v = self.room.save_view(self.kelvin, "Waiting", "activity:waiting")
        flagged = self.room.set_view_flags(
            self.kelvin, v["id"], pinned=True, is_default=True)
        self.assertEqual(flagged["pinned"], 1)
        self.assertEqual(flagged["is_default"], 1)
        self.assertEqual(parse_ask("age:>20m")["age_min"], 1200)
        with self.assertRaises(ValueError):
            parse_ask("age:>soon")
        exported = self.room.export(self.kelvin)
        for table in ("conversations", "runs", "routines", "notifications"):
            self.assertIn(table, exported)


if __name__ == "__main__":
    unittest.main()
