import unittest
from datetime import date, timedelta

from kevoroom.mental_workout import (daily_prompt, level, media_diet,
                                     rest_guard, session_plan, streak,
                                     timer_state)

TODAY = date(2026, 12, 16)


class MentalWorkout(unittest.TestCase):
    def test_prompt_deterministic_and_spanish(self):
        self.assertEqual(daily_prompt(TODAY), daily_prompt(TODAY))
        self.assertNotEqual(daily_prompt(TODAY),
                            daily_prompt(TODAY + timedelta(days=1)))
        self.assertTrue(daily_prompt(TODAY, "es"))
        with self.assertRaises(ValueError):
            daily_prompt("2026-12-16")

    def test_plan_blocks_sum_and_level_caps(self):
        plan = session_plan(completed_sessions=99, minutes=30,
                            north_star="Serve well")
        self.assertEqual(sum(b["minutes"] for b in plan["blocks"]), 30)
        self.assertEqual(plan["level"], 5)
        self.assertEqual([b["kind"] for b in plan["blocks"]],
                         ["handwriting", "reading", "one_question"])
        self.assertIn("no nutrition advice", plan["fuel_note"])
        self.assertIn("does not diagnose", plan["disclaimer"])
        self.assertEqual(level(0), 1)
        self.assertEqual(level(7), 2)
        for m in range(5, 31):
            blocks = session_plan(minutes=m)["blocks"]
            self.assertTrue(all(b["minutes"] > 0 for b in blocks), m)
            self.assertEqual(sum(b["minutes"] for b in blocks), m)
        self.assertEqual(session_plan(north_star=None)["north_star"], "")
        with self.assertRaises(ValueError):
            timer_state(0, float("inf"))
        with self.assertRaises(ValueError):
            rest_guard(9, 1, slept_hours=float("nan"))
        with self.assertRaises(ValueError):
            streak(5, TODAY)
        for bad in (4, 31, True, "30"):
            with self.assertRaises(ValueError):
                session_plan(minutes=bad)

    def test_timer(self):
        self.assertEqual(timer_state(100, 100)["remaining_s"], 1800)
        self.assertTrue(timer_state(0, 1800)["done"])
        self.assertEqual(timer_state(100, 50)["elapsed_s"], 0)

    def test_streak(self):
        days = [TODAY - timedelta(days=n) for n in (1, 2, 3)]
        self.assertEqual(streak(days, TODAY), 3)  # today pending
        self.assertEqual(streak(days + [TODAY], TODAY), 4)
        self.assertEqual(streak([], TODAY), 0)

    def test_media_diet_and_rest_guard(self):
        self.assertTrue(media_diet(20)["within_budget"])
        self.assertEqual(media_diet(50)["over_by"], 20)
        self.assertFalse(rest_guard(9, 2, slept_hours=8)["rest"])
        self.assertTrue(rest_guard(23, 2)["rest"])
        self.assertTrue(rest_guard(9, 6)["rest"])
        self.assertTrue(rest_guard(9, 1, slept_hours=5)["rest"])
        with self.assertRaises(ValueError):
            rest_guard(24, 1)


if __name__ == "__main__":
    unittest.main()
