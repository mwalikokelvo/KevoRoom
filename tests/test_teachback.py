import unittest
from kevoroom.teachback import start, check, concepts

SOURCE = ("Photosynthesis converts sunlight water and carbon dioxide "
          "into glucose and oxygen. Chlorophyll in leaves absorbs "
          "sunlight. Plants release oxygen and store glucose as energy. "
          "Sunlight water chlorophyll glucose oxygen plants leaves energy.")


class Teachback(unittest.TestCase):
    def test_start_prompts_user_as_teacher(self):
        r = start(SOURCE, "anfbooks")
        self.assertIn("Teach me this chapter", r["prompt"])
        self.assertGreaterEqual(len(r["concepts"]), 3)

    def test_vague_short_answer_keeps_asking(self):
        r = check(SOURCE, "Plants do stuff with sunlight basically.")
        self.assertFalse(r["done"])
        self.assertTrue(r["questions"])
        self.assertTrue(r["gaps"])
        self.assertLess(r["confidence"], 0.75)

    def test_clear_explanation_done_with_gaps_listed(self):
        text = ("Photosynthesis is how plants convert sunlight water and "
                "carbon dioxide into glucose and oxygen. Chlorophyll in "
                "the leaves absorbs sunlight, the plant stores glucose "
                "for energy and releases oxygen into the air around it.")
        r = check(SOURCE, text)
        self.assertTrue(r["done"], r)
        self.assertEqual(r["questions"], [])
        self.assertIn("recognition is not production",
                      r["confidence_note"])

    def test_homework_refused_redirects_to_teaching(self):
        r = check(SOURCE, "Please write my essay for me about this.")
        self.assertTrue(r["refused_homework"])
        self.assertFalse(r["done"])

    def test_spanish_mode_requires_spanish(self):
        en = check(SOURCE, "Plants use sunlight and water to make "
                           "glucose and oxygen in their leaves every day "
                           "for energy and growth in the garden outside.",
                   "anfspanish")
        self.assertFalse(en["done"])
        self.assertTrue(any("español" in q for q in en["questions"]))

    def test_bad_inputs(self):
        with self.assertRaises(ValueError):
            start("", "anf")
        with self.assertRaises(ValueError):
            check(SOURCE, "x", "nope")


if __name__ == "__main__":
    unittest.main()
