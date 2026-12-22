from pathlib import Path
import re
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


class RoomGlass(unittest.TestCase):
    def setUp(self):
        static = Path(__file__).resolve().parents[1] / "kevoroom" / "static"
        css = (static / "styles.css").read_text(encoding="utf-8")
        self.assertTrue("Always & Forever dark frost" in css, "dark-frost layer absent")
        self.original_css, self.css = css.split("Always & Forever dark frost", 1)
        self.html = (static / "index.html").read_text(encoding="utf-8")

    def token(self, name):
        return re.search(r"--" + name + r":([^;]+);", self.css).group(1)

    def test_room_uses_guarded_static_material_and_solid_fallback(self):
        self.assertIn('href="/styles.css"', self.html)
        for marker in ('class="topbar"', 'class="rail"', 'id="pill"', 'id="drawer"'):
            self.assertIn(marker, self.html)
        scope = "body:not(.contrast) "
        panel = scope + "main section"
        floating = scope + ":is(.topbar,.rail,#pill,#drawer)"
        solid, glass = self.css.split("@supports", 1)
        for feature in ("(prefers-color-scheme: dark)", "not (prefers-contrast: more)",
                        "not (forced-colors: active)"):
            self.assertIn(feature, solid)
        for selector, role in ((panel, "panel"), (floating, "float")):
            self.assertRegex(solid, re.escape(selector) + r"\s*\{\s*background:var\(--room-" + role
                             + r"-solid\);color:var\(--ink\);backdrop-filter:none;")
            self.assertIn(selector, glass)
            self.assertIn("rgba(var(--room-frost-rgb),var(--room-" + role + "-alpha))", glass)
        self.assertIn("not (prefers-reduced-transparency: reduce)", glass)
        self.assertIn("backdrop-filter:blur(18px) saturate(1.25)", glass)
        self.assertNotRegex(self.css, r"\b(?:animation|transition)(?:-[a-z]+)?:")
        self.assertIn(scope + ":focus-visible{outline-color:var(--focus)}", solid)

    def test_dark_graph_strokes_clear_the_minimum_for_nodes_and_edges(self):
        selector = "body:not(.contrast) :is(.graph-edge,.graph-partner,.graph-conv)"
        rule = re.search(re.escape(selector) + r"\{stroke:var\(--([\w-]+)\)\}", self.css)
        self.assertIsNotNone(rule)
        self.assertIn("background:var(--room-panel-solid);fill:var(--room-panel-solid)", self.css)
        stroke = self.token(rule.group(1))
        self.assertIn(".graph-partner{fill:var(--green);", self.original_css)
        partner_fill = re.search(r"--green:(#[0-9a-f]{6});", self.original_css).group(1)
        for bg in (self.token("room-panel-solid"), partner_fill):
            self.assertGreaterEqual(contrast(stroke, bg), 3)

    def test_declared_composite_contrast_bounds(self):
        # The lightest declared wall behind nonoverlapping sections is the
        # top of the room's gradient. Floating surfaces may cross any content,
        # so bound their backdrop by pure white, not a pleasant dark example.
        self.assertIn("linear-gradient(160deg,var(--room-backdrop-light),#050f0c)", self.css)
        self.assertEqual(float(self.token("room-panel-alpha")), .58)
        self.assertEqual(float(self.token("room-float-alpha")), .70)
        tint = [int(n) for n in self.token("room-frost-rgb").split(",")]
        self.assertEqual(tint, [6, 32, 26])
        surfaces = [self.token("room-panel-solid"), self.token("room-float-solid")]
        for alpha, backdrop in ((.58, self.token("room-backdrop-light")), (.70, "#ffffff")):
            channels = [int(backdrop[i:i+2], 16) for i in (1, 3, 5)]
            surfaces.append("#" + "".join(f"{int(t*alpha + b*(1-alpha) + .99999):02x}"
                                          for t, b in zip(tint, channels)))
        for bg in surfaces:
            for token, minimum in (("ink", 6), ("muted", 4.5), ("focus", 3)):
                with self.subTest(background=bg, token=token):
                    self.assertGreaterEqual(contrast(self.token(token), bg), minimum)

if __name__ == "__main__":
    unittest.main()
