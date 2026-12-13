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

    def test_copy_paste_source_not_done(self):
        r = check(SOURCE, SOURCE)
        self.assertFalse(r["done"])
        self.assertGreater(r["copied_overlap"], 0.35)

    def test_tiny_source_check_rejected(self):
        with self.assertRaises(ValueError):
            check("cat cat cat", "cat " * 30)
        with self.assertRaises(ValueError):
            check(123, "hello there friend")

    def test_vague_substring_no_false_positive(self):
        text = ("Plants fetch sunlight and water, chlorophyll in leaves "
                "absorbs sunlight, glucose stores energy and oxygen is "
                "released by plants into the air every single day here.")
        r = check(SOURCE, text)
        self.assertNotIn("etc", r["vague"])

    def test_spanish_genuine_and_english_with_garnish(self):
        src = ("La fotosíntesis convierte la luz del sol y el agua en "
               "glucosa y oxígeno. La clorofila de las hojas absorbe la "
               "luz del sol. Las plantas liberan oxígeno y guardan la "
               "glucosa como energía en las hojas de la planta.")
        es = check(src, "La fotosíntesis es como las plantas convierten "
                        "la luz del sol y el agua en glucosa y oxígeno, "
                        "porque la clorofila de las hojas absorbe la luz "
                        "y la planta guarda la glucosa como energía para crecer durante "
                        "todo el día en el jardín de la casa también.",
                   "anfspanish")
        self.assertTrue(es["done"], es)
        en = check(SOURCE, "para porque plants use sunlight and water "
                           "to make glucose and oxygen in their leaves "
                           "every day for energy and growth outside.",
                   "anfspanish")
        self.assertFalse(en["done"])

    def test_homework_variants_refused(self):
        for t in ("Draft my essay please", "Solve my homework",
                  "Haz mi tarea", "write\nmy essay for me"):
            self.assertTrue(check(SOURCE, t)["refused_homework"], t)

    def test_keyword_salad_not_done(self):
        from kevoroom.teachback import concepts as _c
        cs = _c(SOURCE)
        for salad in (" ".join(cs * 4),
                      " ".join(cs) + " banana table window garden river "
                      "mountain pencil ocean winter summer market bridge "
                      "candle forest harbor meadow velvet copper",
                      " and ".join(cs * 3)):
            self.assertFalse(check(SOURCE, salad)["done"], salad)

    def test_spanish_garnish_tail_not_done(self):
        r = check(SOURCE, "Plants use sunlight and water to make glucose "
                          "and oxygen in their leaves every day for energy "
                          "and growth in the garden el la de en y que es "
                          "un una con", "anfspanish")
        self.assertFalse(r["done"])

    def test_bad_inputs(self):
        with self.assertRaises(ValueError):
            start("", "anf")
        with self.assertRaises(ValueError):
            check(SOURCE, "x", "nope")


if __name__ == "__main__":
    unittest.main()
