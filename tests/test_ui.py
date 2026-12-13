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

    def test_ui_gate_documented(self):
        ui = (ROOT / "UI.md").read_text(encoding="utf-8")
        self.assertIn("screenshot proof: desktop + mobile", ui)
        self.assertIn("Root cause", ui)


if __name__ == "__main__":
    unittest.main()
