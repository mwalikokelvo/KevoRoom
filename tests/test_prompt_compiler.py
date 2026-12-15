import unittest
from kevoroom.prompting import compile_prompt, detect_complexity, MEMORY_NOTE
from kevoroom.server import TOOLS, dispatch
from kevoroom.core import Room

FULL = dict(outcome="A booking page that takes a date and party size",
            check="Booking a free slot succeeds; a full slot is refused",
            research=["Existing booking code and calendar API docs"],
            examples=["OpenTable date-then-party-size flow"])

class CompilerTest(unittest.TestCase):
    def test_basic_auto_delivers_concise_spec(self):
        out = compile_prompt("Rewrite this sentence politely")
        self.assertEqual((out["mode"], out["status"]), ("BASIC", "ready"))
        self.assertIn("Outcome", out["deliver"])
        self.assertIn("Pass/fail check", out["deliver"])
        self.assertLessEqual(len(out["deliver"]), 1500)
        self.assertEqual(out["memory_note"], MEMORY_NOTE)
        self.assertFalse(out["save_to_memory"])

    def test_detail_auto_asks_clarifying_questions(self):
        out = compile_prompt("Build a complex multi-platform booking "
                             "system with security and research")
        self.assertEqual(out["mode"], "DETAIL")
        self.assertEqual(out["status"], "needs_answers")
        self.assertIsNone(out["deliver"])
        self.assertGreaterEqual(len(out["clarifying_questions"]), 3)

    def test_detail_with_fields_delivers_per_platform(self):
        for platform, marker in (("chatgpt", "**Outcome:**"),
                                 ("claude", "<outcome>"),
                                 ("gemini", "Outcome:"),
                                 ("other", "Outcome -")):
            out = compile_prompt("Booking system", platform=platform,
                                 mode="detail", **FULL)
            self.assertEqual(out["status"], "ready", platform)
            self.assertIn(marker, out["deliver"], platform)
            for field in ("check", "research", "examples"):
                self.assertTrue(out["develop"][field], (platform, field))

    def test_override_and_bad_inputs(self):
        self.assertEqual(compile_prompt("hi there friend",
                                        mode="detail")["mode"], "DETAIL")
        self.assertEqual(detect_complexity("say hello"), "BASIC")
        for bad in (dict(platform="nope"), dict(mode="huge")):
            with self.assertRaises(ValueError):
                compile_prompt("a simple ask here", **bad)
        with self.assertRaises(ValueError):  # pressure rejected, Pyramid
            compile_prompt("IMPORTANT think hard and keep going")
        with self.assertRaises(ValueError):  # massive rejected
            compile_prompt("x " * 3000)

    def test_dispatch_surface(self):
        self.assertIn("compile_prompt", TOOLS)
        room = Room(":memory:")
        reg = room.register_agent("owner", "owner")
        out = dispatch(room, reg["token"], "compile_prompt",
                       {"rough": "Summarize this note in two lines",
                        "platform": "claude"})
        self.assertEqual(out["status"], "ready")
        self.assertIn("<outcome>", out["deliver"])

if __name__ == "__main__":
    unittest.main()
