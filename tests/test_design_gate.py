import unittest
from kevoroom.design_gate import check_brief, contrast, scan_css, ship_check

GOOD = dict(problem="p", user="u", goal="g", why="w", result="r",
            alternatives=["a", "b"], primary_actions=1,
            fonts=["Serif", "Sans"], spacing=[8, 16, 24],
            type_sizes=[16, 24], layout="grid", absolute_count=0,
            components=["BookCard", "PlayBar"],
            states=["empty", "loading", "error", "success"],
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
    def test_scan_css(self):
        a = scan_css("a{font-family:Inter,sans;display:flex;gap:13px;"
                     "position:absolute}:focus{outline:1px}"
                     "@media (prefers-reduced-motion: reduce){}")
        self.assertEqual(a["font_families"], ["inter"])
        self.assertEqual(a["off_scale_spacing"], [13])
        self.assertEqual(a["absolute_count"], 1)
        self.assertTrue(a["reduced_motion"] and a["focus_visible"])
    def test_css_font_ceiling_blocks_ship(self):
        css = "".join(f".{c}{{font-family:{c}font}}" for c in "abcd")
        self.assertFalse(ship_check(GOOD, css)["pass"])

if __name__ == "__main__":
    unittest.main()
