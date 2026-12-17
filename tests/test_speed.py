"""Speed budget + regression guards (SPEED.md). Runs inside the
existing suite: no extra CI job, no network beyond loopback."""
import gzip, json, threading, unittest, urllib.request
from http.server import ThreadingHTTPServer
from kevoroom import Room
from kevoroom.prompting import GATE_TEMPLATE as GATE
from kevoroom.server import STATIC, _static, make_handler

# Shell text the phone PWA pays on a cold load. Measured Dec 17:
# 132,043 raw / ~35,600 gzipped. Budget leaves room to build, not
# room to quietly double.
SHELL = ("index.html", "app.js", "styles.css", "motion.js", "motion.css")
RAW_BUDGET, GZIP_BUDGET = 180_000, 55_000


class SpeedTest(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        k = self.r.register_agent("owner", "owner")
        self.owner = self.r.auth(k["token"]); self.token = k["token"]
        c = self.r.register_agent("codex", "builder", ["read", "post", "claim"])
        self.codex = self.r.auth(c["token"])
        o = self.r.register_agent("outsider", "builder", ["read"])
        self.outsider = self.r.auth(o["token"])
        self.r.create_room(self.owner, "ops")
        self.r.add_member(self.owner, "ops", c["agent_id"])

    def test_hot_paths_are_indexed_not_scans(self):
        names = {x[0] for x in self.r.db.execute(
            "SELECT name FROM sqlite_master WHERE type='index'")}
        for idx in ("idx_messages_room_created", "idx_tasks_room_created",
                    "idx_tasks_status_updated", "idx_tasks_owner_status",
                    "idx_members_agent", "idx_decisions_outcome_created",
                    "idx_decisions_approver"):
            self.assertIn(idx, names)
        plan = " ".join(x[3] for x in self.r.db.execute(
            "EXPLAIN QUERY PLAN SELECT * FROM messages WHERE room_id=? "
            "ORDER BY created DESC LIMIT 50", ("x",)))
        self.assertIn("idx_messages_room_created", plan)
        self.assertNotIn("SCAN messages", plan)

    def test_presence_claim_visibility_unchanged(self):
        t = self.r.create_task(self.owner, "ops", "Build thing", gate=GATE)
        self.r.claim_task(self.codex, t["task_id"])
        claim = lambda actor: next(p["current_claim"] for p in
                                   self.r.presence(actor)
                                   if p["name"] == "codex")
        self.assertEqual(claim(self.owner), "Build thing")
        self.assertEqual(claim(self.codex), "Build thing")  # self
        self.assertIsNone(claim(self.outsider))  # not a member

    def test_task_pagination_is_opt_in(self):
        for i in range(5):
            self.r.create_task(self.owner, "ops", f"task {i}", gate=GATE)
        self.assertEqual(len(self.r.list_tasks(self.owner, "ops")), 5)
        page = self.r.list_tasks(self.owner, "ops", limit=2, offset=2)
        self.assertEqual([t["title"] for t in page], ["task 2", "task 3"])
        self.assertEqual(len(self.r.list_tasks(self.owner, limit=99999)), 5)

    def test_shell_budget(self):
        raw = sum((STATIC / n).stat().st_size for n in SHELL)
        gz = sum(len(_static(n)[1]) for n in SHELL)
        self.assertLessEqual(raw, RAW_BUDGET, f"shell {raw} raw bytes")
        self.assertLessEqual(gz, GZIP_BUDGET, f"shell {gz} gzipped bytes")

    def test_static_gzip_etag_and_api_stays_no_store(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.r))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        try:
            req = urllib.request.Request(base + "/app.js",
                                         headers={"Accept-Encoding": "gzip"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                body = resp.read(); etag = resp.headers["ETag"]
                self.assertEqual(resp.headers["Content-Encoding"], "gzip")
                self.assertEqual(resp.headers["Cache-Control"], "no-cache")
                self.assertEqual(gzip.decompress(body),
                                 (STATIC / "app.js").read_bytes())
                self.assertLess(len(body), len(gzip.decompress(body)) // 2)
            req = urllib.request.Request(base + "/app.js",
                                         headers={"If-None-Match": etag})
            try:
                urllib.request.urlopen(req, timeout=5); self.fail("want 304")
            except urllib.error.HTTPError as e:
                self.assertEqual(e.code, 304); self.assertEqual(e.read(), b"")
            # API JSON: never cached, never compressed.
            req = urllib.request.Request(
                base + "/api/whoami", data=b'{"args":{}}', method="POST",
                headers={"Content-Type": "application/json",
                         "Accept-Encoding": "gzip",
                         "Authorization": "Bearer " + self.token})
            with urllib.request.urlopen(req, timeout=5) as resp:
                self.assertEqual(resp.headers["Cache-Control"], "no-store")
                self.assertIsNone(resp.headers.get("Content-Encoding"))
                self.assertEqual(json.loads(resp.read())["name"], "owner")
        finally:
            srv.shutdown(); srv.server_close()


if __name__ == "__main__":
    unittest.main()
