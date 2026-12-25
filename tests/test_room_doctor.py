import unittest

from kevoroom.room_doctor import doctor_report

GOOD = {"tidy-notes": {"SKILL.md": "---\nname: tidy-notes\n"
                        "description: Tidy the user notes into a clean list when asked to organise them.\n---\n## Outcome\nClean list.\n## Check\nCount matches.\n"}}


class RoomDoctorTests(unittest.TestCase):
    def test_healthy_inputs_report_ok(self):
        out = doctor_report(skills=GOOD, tools_available=["a", "b"],
                            tools_used=["a", "b"], memory_items=0,
                            chat_items=3, last_export_days=1,
                            roles=["assistant", "builder"])
        self.assertEqual(out["overall"], "ok")
        self.assertEqual(len(out["checks"]), 5)

    def test_unknown_is_warn_never_ok(self):
        out = doctor_report()
        self.assertEqual(out["overall"], "warn")
        by_id = {c["id"]: c for c in out["checks"]}
        self.assertEqual(by_id["skills"]["status"], "warn")
        self.assertEqual(by_id["own-export"]["status"], "warn")

    def test_unused_tools_flagged_with_names(self):
        out = doctor_report(tools_available=["a", "b", "c", "d"],
                            tools_used=["a"])
        check = [c for c in out["checks"] if c["id"] == "unused-tools"][0]
        self.assertEqual(check["status"], "warn")
        self.assertEqual(check["unused"], ["b", "c", "d"])
        self.assertIn("UNVERIFIED", check["next_step"])

    def test_stale_export_is_fix_and_memory_warns(self):
        out = doctor_report(memory_items=12, chat_items=0,
                            last_export_days=90)
        by_id = {c["id"]: c for c in out["checks"]}
        self.assertEqual(by_id["own-export"]["status"], "fix")
        self.assertEqual(by_id["memory-vs-chats"]["status"], "warn")
        self.assertEqual(out["overall"], "fix")

    def test_bad_input_rejected(self):
        with self.assertRaises(ValueError):
            doctor_report(tools_available="not-a-list")
        with self.assertRaises(ValueError):
            doctor_report(last_export_days="soon")


if __name__ == "__main__":
    unittest.main()
