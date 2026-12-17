import unittest
from kevoroom.design_gate import check_brief, contrast, scan_css, ship_check

GOOD = dict(problem="p", user="u", goal="g", why="w", result="r",
            alternatives=["a", "b"], primary_actions=1,
            fonts=["Serif", "Sans"], spacing=[8, 16, 24],
            type_sizes=[16, 24], layout="grid", absolute_count=0,
            components=["BookCard", "PlayBar"],
            states=["empty", "loading", "error", "success",
                    "focus", "disabled"],
            colours=[("#111111", "#ffffff", False)], min_target_px=48,
            long_text_tested=True, motion_ms=250, stagger_ms=60,
            reduced_motion=True, screenshots=["desktop", "mobile"],
            unknown=[{"q": "density?", "test": "user device"}])

class T(unittest.TestCase):
    def test_good_passes_but_visual_unverified(self):
        self.assertEqual(check_brief(GOOD), [])
        r = ship_check(GOOD)
        self.assertTrue(r["pass"]); self.assertIn("UNVERIFIED", r["visual"])
    def test_contrast(self):
        self.assertAlmostEqual(contrast("#000", "#fff"), 21, places=1)
        self.assertLess(contrast("#aaaaaa", "#ffffff"), 4.5)
        with self.assertRaises(ValueError):
            contrast("red", "#fff")
    def test_catches_the_old_failures(self):
        bad = dict(GOOD, problem="", alternatives=["only"], primary_actions=4,
                   fonts=list("abcde"), spacing=[7, 13], layout="absolute",
                   components=["Frame 123"], states=["empty"],
                   colours=[("#aaaaaa", "#ffffff", False)], min_target_px=28,
                   long_text_tested=False, motion_ms=2000, reduced_motion=False,
                   screenshots=[], unknown=["dunno"])
        p = " ".join(check_brief(bad))
        for word in ("problem", "alternatives", "primary", "font", "off scale",
                     "flow", "unnamed", "states", "contrast", "44px",
                     "long", "600ms", "reduced-motion", "screenshot", "test plan"):
            self.assertIn(word, p)
    def test_omission_is_not_a_pass(self):
        # Review regression: leaving fields out used to pass by default.
        thin = dict(problem="p", user="u", goal="g", why="w", result="r",
                    alternatives=["a", "b"],
                    states=["empty", "loading", "error", "success",
                            "focus", "disabled"],
                    long_text_tested=True, screenshots=["desktop", "mobile"])
        p = " ".join(check_brief(thin))
        for word in ("fonts", "colours", "spacing", "type_sizes",
                     "components", "44px", "flow", "primary"):
            self.assertIn(word, p)
        self.assertFalse(ship_check(thin)["pass"])
    def test_malformed_values_are_problems_not_crashes(self):
        self.assertTrue(check_brief(None))
        self.assertTrue(check_brief("pretty please"))
        bad = dict(GOOD, alternatives="ab", screenshots="desktopmobile",
                   states="empty loading error success focus disabled",
                   colours=[("#zzzzzz", "#fff", False), "x", (1, 2, "yes")],
                   min_target_px=None, motion_ms="fast", primary_actions=True,
                   spacing=[True, "16"], absolute_count=-1,
                   unknown=[{"q": "", "test": "t"}])
        p = check_brief(bad)  # must not raise
        self.assertTrue(any("must be a list" in x for x in p))
        self.assertFalse(ship_check(bad)["pass"])
        self.assertTrue(check_brief(dict(GOOD, alternatives=["a", "A"])))
        self.assertTrue(check_brief(dict(GOOD, absolute_count=1,
                                         absolute_justified=True)))
        self.assertEqual(check_brief(dict(GOOD, absolute_count=1,
                                          absolute_justified="badge overlay")), [])
        self.assertEqual(check_brief(dict(GOOD, spacing=[176])), [])
        self.assertTrue(check_brief(dict(GOOD, spacing=[170])))
    def test_scan_css(self):
        a = scan_css("a{font-family:Inter,sans;display:flex;gap:13px;"
                     "position:absolute}:focus{outline:1px}"
                     "@media (prefers-reduced-motion: reduce){}")
        self.assertEqual(a["font_families"], ["inter"])
        self.assertEqual(a["off_scale_spacing"], [13])
        self.assertEqual(a["absolute_count"], 1)
        self.assertTrue(a["reduced_motion"] and a["focus_visible"])
    def test_scan_css_sees_vars_shorthand_and_rem(self):
        # Review regression: our own styles.css hides Georgia in var(),
        # system-ui in a font: shorthand, and all spacing in rem --
        # the first audit called that "structure passes".
        css = (":root{--serif:Georgia,serif}"
               "body{font:400 1.125rem/1.55 system-ui,sans-serif;"
               "padding:.8rem 1rem;margin:1em}"
               "h1{font-family:var(--serif)}"
               "code{font-family:ui-monospace,monospace}"
               "/* a{font-family:Fakely;gap:99px;position:absolute} */")
        a = scan_css(css)
        self.assertEqual(a["font_families"],
                         ["georgia", "system-ui", "ui-monospace"])
        self.assertTrue(a["fonts_over_ceiling"])
        self.assertEqual(a["off_scale_spacing"], [12.8])
        self.assertEqual(a["spacing_unaudited"], 1)
        self.assertEqual(a["absolute_count"], 0)
    def test_css_problems_block_ship_not_just_fonts(self):
        css = "".join(f".{c}{{font-family:{c}font}}" for c in "abcd")
        self.assertFalse(ship_check(GOOD, css)["pass"])
        r = ship_check(GOOD, "a{display:flex;gap:13px;position:absolute;"
                             "transition:all .2s}")
        p = " ".join(r["problems"])
        self.assertFalse(r["pass"])
        for word in ("off scale", ":focus", "reduced-motion", "absolute"):
            self.assertIn(word, p)
        clean = ("a{font-family:Georgia,serif;display:flex;gap:1rem;"
                 "padding:8px}:focus{outline:2px solid}")
        self.assertTrue(ship_check(GOOD, clean)["pass"])

if __name__ == "__main__":
    unittest.main()
