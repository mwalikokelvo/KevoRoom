import json, threading, unittest, urllib.request
from http.server import ThreadingHTTPServer
from kevoroom.core import Room
from kevoroom.server import STATIC, dispatch, make_handler
from kevoroom.prompting import GATE_TEMPLATE as GATE

class PwaTest(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        self.owner = self.room.register_agent("kelvin", "owner")
        self.kelvin = self.room.auth(self.owner["token"])
        self.bot = self.room.register_agent("codex", "builder", ["read", "post", "claim"])
        self.codex = self.room.auth(self.bot["token"])
        self.room.create_room(self.kelvin, "ops")
        self.room.add_member(self.kelvin, "ops", self.bot["agent_id"])

    def test_dashboard_buckets_owner_only_and_while_paused(self):
        self.room.request_decision(self.codex, "ops", "Ship it?", "Yes")
        t = self.room.create_task(self.codex, "ops", "Build PWA", "KevoRoom", gate=GATE)["task_id"]
        self.room.claim_task(self.codex, t)
        done = self.room.create_task(self.codex, "ops", "Old work", gate=GATE)["task_id"]
        self.room.claim_task(self.codex, done)
        self.room.complete_task(self.codex, done, "tests green")
        self.room.verify_task(self.kelvin, done)
        d = dispatch(self.room, self.owner["token"], "dashboard", {"day_start": 0})
        self.assertEqual(len(d["decisions"]), 1)
        self.assertEqual([x["title"] for x in d["in_flight"]], ["Build PWA"])
        self.assertEqual([x["title"] for x in d["done_today"]], ["Old work"])
        self.assertIn("Needs you: 1", d["summary"])
        self.assertTrue(any(p["name"] == "codex" and "stale" in p for p in d["presence"]))
        with self.assertRaises(PermissionError):
            dispatch(self.room, self.bot["token"], "dashboard", {})
        self.room.set_pause(self.kelvin, "global", paused=True)
        d = self.room.dashboard(self.kelvin)
        self.assertTrue(d["global_paused"])  # Kelvin can still see + resume
        # Emergency stop stops agents, not Kelvin: owner decides while paused.
        did = d["decisions"][0]["id"]
        self.assertTrue(self.room.decide(self.kelvin, did, "Rejected")["ok"])
        with self.assertRaises(PermissionError):
            self.room.post_message(self.codex, "ops", "still paused")

    def test_dashboard_counts_beyond_page_and_bad_day_start(self):
        for i in range(55):
            self.room.request_decision(self.codex, "ops", f"Question {i}?")
        d = self.room.dashboard(self.kelvin, float("inf"))
        self.assertEqual(d["counts"]["decisions"], 55)
        self.assertIn("Needs you: 55", d["summary"])
        self.assertEqual(len(d["decisions"]), 50)

    def test_static_shell_manifest_and_offline_rules(self):
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        for text in ("Asks waiting on you", "In flight", "Blocked", "Done today",
                     "Emergency stop", "manifest.webmanifest", "Ask",
                     "New view", "activity:waiting", "partner-orbit",
                     "kevo-orb", "Mission Control", "Inbox", "Board", "Timeline", "Automation builder", "Private catalogue",
                     "Public rooms"):
            self.assertIn(text, html)
        manifest = json.loads((STATIC / "manifest.webmanifest").read_text(encoding="utf-8"))
        self.assertEqual(manifest["display"], "standalone")
        self.assertTrue(manifest["icons"])
        sw = (STATIC / "sw.js").read_text(encoding="utf-8")
        self.assertIn('url.pathname.startsWith("/api/")', sw)
        self.assertIn("url.origin !== self.location.origin", sw)
        self.assertIn("fetch(e.request).then", sw)  # network-first shell
        self.assertNotIn("localStorage", sw)
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("innerHTML", app)  # room text can never inject markup
        self.assertIn("kevoroom-owner-token", app)
        self.assertIn("clearDashboard", app)  # forget/auth-fail clears screen
        self.assertIn("Showing ", app)  # truncation surfaced
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        self.assertIn("body.large", css); self.assertIn("body.contrast", css)
        for text in ("kevo-orb", "orbital-arc", "partner-orbit", "timeline",
                     "prefers-reduced-motion", "backdrop-filter"):
            self.assertIn(text, css)
        for text in ("askRoom", "renderActivity", "renderOrbit", "save_view", "activity:waiting", "15000", "activeAsk", "setInterface"):
            self.assertIn(text, app)
        self.assertEqual(manifest["theme_color"], "#04110f")
        self.assertIn("ellipse", (STATIC / "icon.svg").read_text(encoding="utf-8"))

    def test_http_serves_pwa_with_security_headers(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.room))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            base = f"http://127.0.0.1:{srv.server_address[1]}"
            with urllib.request.urlopen(base + "/") as r:
                self.assertIn(b"Kevo Room", r.read())
                self.assertIn("default-src 'self'", r.headers["Content-Security-Policy"])
                self.assertEqual(r.headers["X-Content-Type-Options"], "nosniff")
            with urllib.request.urlopen(base + "/manifest.webmanifest") as r:
                self.assertEqual(json.load(r)["short_name"], "Kevo Room")
            with self.assertRaises(Exception):
                urllib.request.urlopen(base + "/../core.py")
        finally:
            srv.shutdown()

if __name__ == "__main__":
    unittest.main()
