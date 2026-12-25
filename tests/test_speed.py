"""Speed budget + regression guards (SPEED.md). Runs inside the
existing suite: no extra CI job, no network beyond loopback."""
import gzip, http.client, json, socket, threading, time, unittest
import urllib.request
from http.server import ThreadingHTTPServer
from kevoroom import Room
from kevoroom.prompting import GATE_TEMPLATE as GATE
from kevoroom.hardening import RateLimiter, WebPolicy
from kevoroom.server import STATIC, _static, make_handler

# Shell text the phone PWA pays on a cold load. Measured Dec 17:
# 132,043 raw / ~35,600 gzipped (142,308 / 38,387 after the bot
# UI landed). Dec 25: brief-ACK tracker + fleet-health gates
# (9 proof tables/forms, forms generated from JS specs after a
# compaction pass) measured 181,928 raw / 48,831 gzipped; raw
# budget raised to 190,000 with the gzip budget -- the actual
# cold-load cost -- unchanged. Budget leaves room to build, not
# room to quietly double.
SHELL = ("index.html", "app.js", "styles.css", "motion.js", "motion.css")
RAW_BUDGET, GZIP_BUDGET = 190_000, 55_000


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
        # A non-owner member of the room sees it too (the batched
        # membership set, not the old per-agent _is_member query).
        m = self.r.register_agent("teammate", "builder", ["read"])
        self.r.add_member(self.owner, "ops", m["agent_id"])
        self.assertEqual(claim(self.r.auth(m["token"])), "Build thing")
        # #105 future-heartbeat guard survives the rewrite, both places:
        # the main loop and the paused self-only branch.
        future = int(time.time()) + 86400
        self.r.db.execute("UPDATE agents SET last_heartbeat=?", (future,))
        self.r.db.commit()
        self.assertFalse(any(p["online"] for p in self.r.presence(self.owner)))
        self.r.set_pause(self.owner, "agent", self.outsider["id"], True)
        paused = self.r.presence(self.outsider)
        self.assertEqual(len(paused), 1); self.assertFalse(paused[0]["online"])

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


    def _serve(self, limiter=None, policy=None):
        srv = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            make_handler(self.r, limiter=limiter,
                         policy=policy or WebPolicy({})))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close); self.addCleanup(srv.shutdown)
        return srv.server_address[1]

    def test_429_retry_after_and_static_304_share_headers(self):
        # #104 cache/ETag and #105 Retry-After go through one _headers
        # extra type; pin both on one keep-alive connection.
        port = self._serve(RateLimiter({"default": (1, 60)},
                                       clock=lambda: 1000.0))
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        self.addCleanup(conn.close)
        auth = {"Content-Type": "application/json",
                "Authorization": "Bearer " + self.token}
        conn.request("POST", "/api/whoami", '{"args":{}}', auth)
        resp = conn.getresponse(); self.assertEqual(resp.status, 200)
        resp.read()
        conn.request("POST", "/api/whoami", '{"args":{}}', auth)
        resp = conn.getresponse()
        self.assertEqual(resp.status, 429)
        self.assertEqual(resp.getheader("Retry-After"), "61")
        self.assertEqual(resp.getheader("Cache-Control"), "no-store")
        self.assertIsNone(resp.getheader("Connection"))  # body read
        resp.read()
        conn.request("GET", "/app.js")
        resp = conn.getresponse(); self.assertEqual(resp.status, 200)
        etag = resp.getheader("ETag"); resp.read()
        self.assertTrue(etag)
        conn.request("GET", "/app.js", headers={"If-None-Match": etag})
        resp = conn.getresponse()
        self.assertEqual(resp.status, 304)
        self.assertEqual(resp.getheader("ETag"), etag)
        self.assertEqual(resp.getheader("Cache-Control"), "no-cache")
        self.assertEqual(resp.read(), b"")

    def test_unread_body_rejects_close_the_connection(self):
        # Keep-alive must never parse an unread body as the next request.
        port = self._serve()
        bearer = "Authorization: Bearer " + self.token + "\r\n"
        cases = [
            (403, "POST /api/whoami HTTP/1.1\r\nHost: evil.example\r\n"
                  + bearer + "Content-Length: 2\r\n\r\n{}"),
            (400, "POST /api/whoami HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                  + bearer + "Transfer-Encoding: chunked\r\n\r\n"
                  "2\r\n{}\r\n0\r\n\r\n"),
            (400, "POST /api/whoami HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                  + bearer + "Content-Length: 1000001\r\n\r\n{}"),
            (400, "POST /api/whoami HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                  + bearer + "Content-Length: abc\r\n\r\n{}"),
            (405, "PUT /api/whoami HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                  "Content-Length: 2\r\n\r\n{}"),
            (200, "GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                  "Content-Length: 2\r\n\r\n{}"),
            # Stdlib 501: send_error alone never closed the socket.
            (501, "TRACE /health HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                  "Content-Length: 2\r\n\r\n{}"),
        ]
        for want, raw in cases:
            with socket.create_connection(("127.0.0.1", port), 5) as s:
                s.sendall(raw.encode())
                chunks = []
                while True:  # ends only when the server closes
                    chunk = s.recv(4096)
                    if not chunk:
                        break
                    chunks.append(chunk)
            head = b"".join(chunks).split(b"\r\n\r\n", 1)[0]
            self.assertIn(f" {want} ".encode(), head.split(b"\r\n")[0])
            self.assertIn(b"Connection: close", head)

    def test_keep_alive_refusal_inherits_no_cors_origin(self):
        # One socket, two requests: the refused second request must
        # not carry the first request's allowlisted CORS origin.
        port = self._serve(policy=WebPolicy(
            {"KEVOROOM_ALLOWED_ORIGINS": "https://room.example"}))
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        self.addCleanup(conn.close)
        conn.request("GET", "/health",
                     headers={"Origin": "https://room.example"})
        resp = conn.getresponse(); resp.read()
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.getheader("Access-Control-Allow-Origin"),
                         "https://room.example")
        conn.request("GET", "/health",
                     headers={"Origin": "https://evil.example"})
        resp = conn.getresponse(); resp.read()
        self.assertEqual(resp.status, 403)
        self.assertIsNone(resp.getheader("Access-Control-Allow-Origin"))

    def test_inbox_says_when_capped(self):
        room_id = self.r.db.execute(
            "SELECT id FROM rooms WHERE name='ops'").fetchone()[0]
        self.r.db.executemany(
            "INSERT INTO tasks(id,room_id,title,repo,status,created,updated)"
            " VALUES(?,?,?,'','Queued',?,?)",
            [(f"t{i}", room_id, f"task {i}", i, i) for i in range(201)])
        self.r.db.commit()
        box = self.r.inbox(self.owner)
        self.assertEqual(len(box["queued_tasks"]), 200)
        self.assertEqual(box["queued_tasks"][0]["title"], "task 0")
        self.assertEqual(box["truncated"],
                         {"mentions": False, "decisions": False,
                          "queued_tasks": True, "notifications": False})


if __name__ == "__main__":
    unittest.main()
