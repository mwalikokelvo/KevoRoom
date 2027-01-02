"""Font rule (owner, Jan 2 2027): display/house font only for
headings, buttons and character places. Body, errors, settings,
long text and small sizes use the clean readable face
(var(--font-read), a system sans stack). Failure names the
replacement. Runs in CI via unittest discover."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "anfroom" / "static"
REPLACEMENT = "use var(--font-read) (clean readable system sans)"

# House/display faces, by name or by token that resolves to them.
HOUSE = ("always forever sans", "var(--serif)", "var(--font-display)")

# Selectors allowed the house/display face: headings, buttons,
# character places (brand, seat initial, avatar, crest glyph).
ALLOWED = re.compile(
    r"(^|[\s>+~])(h1|h2|button)\b"
    r"|\.(brand|button-link|seat-initial|avatar|crest|arch-fleur)\b")


def violations(css):
    """Selectors setting a house/display face outside allowed places."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    css = re.sub(r"@font-face\s*\{[^}]*\}", "", css)
    found = []
    for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        for decl in re.findall(r"(?:font-family|font)\s*:\s*([^;}]+)",
                               body, re.I):
            if not any(h in decl.lower() for h in HOUSE):
                continue
            for sel in selectors.split(","):
                sel = sel.strip()
                # Token definitions on :root are not applications.
                if sel in (":root", "body.contrast") or not sel:
                    continue
                if not ALLOWED.search(sel):
                    found.append(
                        f"{sel} sets house/display font ({decl.strip()}); "
                        f"{REPLACEMENT} for body/error/settings/long/"
                        f"small text")
    return found


class FontRuleTests(unittest.TestCase):
    def test_no_house_font_outside_headings_buttons_character(self):
        bad = []
        for css_file in sorted(STATIC.glob("*.css")):
            bad += [f"{css_file.name}: {v}"
                    for v in violations(css_file.read_text("utf-8"))]
        self.assertEqual(bad, [], "\n".join(bad))

    def test_body_and_errors_use_readable_token(self):
        css = (STATIC / "styles.css").read_text("utf-8")
        self.assertIn("--font-read:system-ui", css)
        self.assertRegex(css, r"body\{[^}]*var\(--font-read\)")
        self.assertRegex(css, r"\.field-error\{[^}]*var\(--font-read\)")
        read = re.search(r"--font-read:([^;}]+)", css).group(1).lower()
        self.assertNotIn("always forever", read)
        self.assertNotIn("http", read)  # no download/CDN face

    def test_android_and_launcher_errors_use_system_face(self):
        java = next((ROOT / "packaging/android").rglob(
            "MainActivity.java")).read_text("utf-8")
        # Retry dialog + showMessage keep the platform default face.
        self.assertNotIn("setTypeface", java)
        self.assertNotIn("Typeface", java)
        launcher = (ROOT / "packaging/launcher.py").read_text("utf-8")
        self.assertIn("font-family:sans-serif", launcher)
        self.assertNotIn("Always Forever", launcher)

    def test_scanner_fails_on_error_display_and_passes_clean(self):
        bad = (".field-error{font-family:var(--serif)}"
               "body{font:400 1rem \"Always Forever Sans\",sans-serif}"
               ".meta{font-family:\"Always Forever Sans Display\"}")
        found = violations(bad)
        self.assertEqual(len(found), 3, found)
        self.assertTrue(all("var(--font-read)" in f for f in found))
        good = ("h1,h2{font-family:var(--font-display)}"
                "button{font-family:\"Always Forever Sans\",sans-serif}"
                ".avatar{font-family:var(--serif)}"
                "body{font:400 1rem var(--font-read)}"
                ".field-error{font-family:var(--font-read)}")
        self.assertEqual(violations(good), [])


if __name__ == "__main__":
    unittest.main()
