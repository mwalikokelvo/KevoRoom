import pathlib
import unittest

STATIC = pathlib.Path(__file__).resolve().parents[1] / "kevoroom" / "static"
ROOT = STATIC.parents[1]


class UiGateTests(unittest.TestCase):
    def test_shell_groups_and_tokens(self):
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        for text in ('class="rail"', 'data-group="overview"', 'data-group="work"',
                     'data-group="partners"', 'data-group="code"', 'data-group="more"'):
            self.assertIn(text, html)
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        for text in ("--space-3", "--radius", ".rail button[aria-pressed",
                     "prefers-reduced-motion", "body.contrast", "body.large"):
            self.assertIn(text, css)
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        self.assertIn("uiShell", app)
        self.assertNotIn("innerHTML", app)

    def test_every_section_mapped_once_and_mobile_a11y_kept(self):
        import re
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        headings = re.findall(r'<section[^>]*aria-labelledby="([^"]+)"', html)
        for h in headings:
            shell = app[app.index("const groups="):app.index("const owner=")]
            self.assertEqual(shell.count(f'"{h}"'), 1, h)
        self.assertNotIn(".top-actions button:not(#refresh){display:none}", css)
        self.assertIn("showGroupFor", app)
        self.assertIn('reducedMotion.matches?"auto":"smooth"', app)

    def test_original_identity_no_cosmic_clone(self):
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        for banned in ("kevo-orb", "orbit-ring", "orbital-arc", "mini-orb",
                       'class="stars"', "One room.<br>Every partner in orbit"):
            self.assertNotIn(banned, html)
        self.assertNotIn('"planet"', app)
        self.assertNotIn("Moons:", app)
        for ours in ("Always &amp; Forever", "One room.<br>One table.",
                     "seat-grid", "arch-fleur", 'data-interface="table"'):
            self.assertIn(ours, html)
        for token in ("--green:#0b3d2e", "--gold:#b8860b", "--cream:#f7f1e3"):
            self.assertIn(token, css)
        for banned in (".stars", ".kevo-orb", ".planet", ".orbit-ring"):
            self.assertNotIn(banned, css)
        self.assertIn("body.contrast input", css)
        self.assertIn('"planets") name = "table"', app)

    def test_ui_gate_documented(self):
        ui = (ROOT / "UI.md").read_text(encoding="utf-8")
        self.assertIn("screenshot proof: desktop + mobile", ui)
        self.assertIn("Root cause", ui)


if __name__ == "__main__":
    unittest.main()
