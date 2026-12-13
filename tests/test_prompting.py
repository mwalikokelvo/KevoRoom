import copy
import os
import tempfile
import unittest

from kevoroom.core import Room
from kevoroom.prompting import GATE_TEMPLATE, validate_gate, validate_prompt_text
from kevoroom.server import TOOLS, dispatch

GATE = GATE_TEMPLATE


class PromptGateValidatorTest(unittest.TestCase):
    def test_template_passes_and_aliases_normalize(self):
        gate = copy.deepcopy(GATE)
        gate["pass_fail_check"] = gate.pop("check")
        gate["taste_examples"] = gate.pop("examples")
        out = validate_gate(gate)
        self.assertEqual(out["check"], GATE["check"])
        self.assertEqual(out["examples"], GATE["examples"])

    def test_missing_fields_and_placeholders_rejected(self):
        for field in ("outcome", "check", "research", "interview", "examples"):
            gate = {k: v for k, v in GATE.items() if k != field}
            with self.assertRaises(ValueError, msg=field):
                validate_gate(gate)
        gate = dict(GATE, outcome="tbd", check="todo")
        with self.assertRaises(ValueError):
            validate_gate(gate)
        with self.assertRaises(ValueError):
            validate_gate(None)
        with self.assertRaises(ValueError):
            validate_gate(dict(GATE, surprise="extra field here"))

    def test_interview_needed_and_unclear_block_building(self):
        gate = dict(GATE, interview={"status": "needed"})
        with self.assertRaises(ValueError) as cm:
            validate_gate(gate)
        self.assertIn("interview", str(cm.exception))
        gate = dict(GATE, unclear=True)  # clear note is not enough
        with self.assertRaises(ValueError):
            validate_gate(gate)
        gate = dict(GATE, unclear=True, interview={
            "status": "answered",
            "questions": ["Which dialect first?"],
            "answers": ["Kelvin: Mexican Spanish first"]})
        self.assertEqual(validate_gate(gate)["interview"]["status"],
                         "answered")

    def test_pressure_and_massive_rejected(self):
        for bad in ("IMPORTANT: do this now",
                    "DO THIS RIGHT NOW PLEASE",
                    "think hard and keep going, don't be lazy",
                    "x" * 4001,
                    "\n".join(f"{i}. step text here" for i in range(1, 20))):
            with self.assertRaises(ValueError, msg=bad[:30]):
                validate_prompt_text(bad)
        # Honest markers and acronyms are not shouting.
        validate_prompt_text("Mark real-device look UNVERIFIED; CI green")
        gate = dict(GATE, outcome="IMPORTANT outcome that must ship today")
        with self.assertRaises(ValueError):
            validate_gate(gate)


class PromptGatePathsTest(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        self.owner = self.room.register_agent("kelvin", "owner")
        self.kelvin = self.room.auth(self.owner["token"])
        self.bot = self.room.register_agent("codex", "builder",
                                            ["read", "post", "claim"])
        self.codex = self.room.auth(self.bot["token"])
        self.room.create_room(self.kelvin, "ops")
        self.room.add_member(self.kelvin, "ops", self.bot["agent_id"])

    def test_ungated_task_is_intake_until_gate_attached(self):
        out = self.room.create_task(self.codex, "ops", "Build the widget")
        self.assertEqual(out["status"], "Proposed")
        self.assertEqual(out["prompt_gate"], "missing")
        self.assertIn("interview_questions", out)
        with self.assertRaises(PermissionError):
            self.room.claim_task(self.codex, out["task_id"])
        attached = self.room.attach_prompt_gate(
            self.codex, out["task_id"], GATE)
        self.assertEqual(attached["status"], "Queued")
        self.room.claim_task(self.codex, out["task_id"])
        listed = self.room.list_tasks(self.kelvin, "ops")[0]
        self.assertEqual(listed["prompt_gate"]["outcome"], GATE["outcome"])

    def test_gated_task_queues_and_pressure_title_rejected(self):
        out = self.room.create_task(self.codex, "ops", "Ship gate",
                                    gate=GATE)
        self.assertEqual((out["status"], out["prompt_gate"]),
                         ("Queued", "passed"))
        with self.assertRaises(ValueError):
            self.room.create_task(self.codex, "ops",
                                  "IMPORTANT ship it think hard")
        with self.assertRaises(ValueError):
            self.room.create_task(self.codex, "ops", "Half gate",
                                  gate={"outcome": "only an outcome here"})

    def test_ask_queue_and_assign_need_gate(self):
        self.room.create_task(self.codex, "ops", "Sweep the lanes")
        out = self.room.ask_command(self.kelvin, "queue sweep the lanes")
        self.assertTrue(out["needs_gate"])
        self.assertEqual(self.room.list_tasks(self.kelvin, "ops")[0]["status"],
                         "Proposed")  # nothing changed
        out = self.room.ask_command(self.kelvin, "assign sweep the lanes "
                                    "to codex", confirm=True)
        self.assertTrue(out["needs_gate"])
        preview = self.room.ask_command(
            self.kelvin, "queue sweep the lanes", gate=GATE)
        self.assertTrue(preview["needs_confirm"])
        done = self.room.ask_command(
            self.kelvin, "queue sweep the lanes", confirm=True, gate=GATE)
        self.assertTrue(done["done"])
        assigned = self.room.ask_command(
            self.kelvin, "assign sweep the lanes to codex", confirm=True)
        self.assertTrue(assigned["done"])

    def test_registry_and_harvest_gate_before_building(self):
        self.room.registry_add(self.kelvin, "Orbit home", status="learned")
        with self.assertRaises(ValueError):
            self.room.registry_update(self.kelvin, "Orbit home",
                                      status="queued")
        out = self.room.registry_update(self.kelvin, "Orbit home",
                                        status="queued", gate=GATE)
        self.assertEqual(out["prompt_gate"]["check"], GATE["check"])
        # Harvest batch is atomic: one ungated queued candidate rejects all.
        with self.assertRaises(ValueError):
            self.room.harvest_check(self.kelvin, "study", [
                "Fresh idea",
                {"capability": "Rushed idea", "status": "queued"}])
        self.assertEqual(self.room.registry_list(self.kelvin)["total"], 1)
        out = self.room.harvest_check(self.kelvin, "study", [
            {"capability": "Rushed idea", "status": "queued", "gate": GATE}])
        self.assertEqual(out["results"][0]["action"], "registered-queued")

    def test_dispatch_surface(self):
        self.assertIn("attach_prompt_gate", TOOLS)
        self.assertIn("validate_prompt_gate", TOOLS)
        out = dispatch(self.room, self.bot["token"], "validate_prompt_gate",
                       {"gate": GATE})
        self.assertTrue(out["ok"])
        out = dispatch(self.room, self.bot["token"], "create_task",
                       {"room": "ops", "title": "Via dispatch", "gate": GATE})
        self.assertEqual(out["status"], "Queued")

    def test_legacy_db_migration_adds_gate_column(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "legacy.db")
            room = Room(path)
            owner = room.register_agent("kelvin", "owner")
            kelvin = room.auth(owner["token"])
            room.create_room(kelvin, "ops")
            task = room.create_task(kelvin, "ops", "Old queued work",
                                    gate=GATE)
            room.db.execute("ALTER TABLE tasks DROP COLUMN prompt_gate")
            room.db.commit(); room.db.close()
            reopened = Room(path)  # migration re-adds '' = gate missing
            kelvin2 = reopened.auth(owner["token"])
            listed = reopened.list_tasks(kelvin2, "ops")[0]
            self.assertIsNone(listed["prompt_gate"])
            reopened.attach_prompt_gate(kelvin2, task["task_id"], GATE)
            reopened.db.close()


if __name__ == "__main__":
    unittest.main()
