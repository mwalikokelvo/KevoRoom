"""Token lifecycle + Host/Origin validation. Synthetic tokens only."""
import hashlib, hmac, http.client, json, threading, time, unittest
from http.server import ThreadingHTTPServer
from unittest import mock

from kevoroom import Room
from kevoroom import tokens as tokens_mod
from kevoroom.hardening import RateLimiter, WebPolicy, parse_host
from kevoroom.server import dispatch, handle_github_webhook, make_handler


class TokenLifecycle(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        o = self.r.register_agent("owner", "owner")
        self.otok, self.owner = o["token"], self.r.auth(o["token"])
        b = self.r.register_agent("partner", "builder", ["read", "post"])
        self.ptok, self.pid = b["token"], b["agent_id"]
        self.partner = self.r.auth(self.ptok)

    def test_new_token_shape_hash_only_and_list_redacted(self):
        self.assertTrue(self.ptok.startswith("kr1."))
        rows = [dict(r) for r in self.r.db.execute(
            "SELECT * FROM agent_tokens")]
        self.assertNotIn(self.ptok, json.dumps(rows))
        self.assertNotIn(self.ptok.split(".", 2)[2], json.dumps(rows))
        listed = self.r.token_list(self.owner)
        self.assertNotIn("token_hash", json.dumps(listed))
        self.assertNotIn(self.ptok.split(".", 2)[2], json.dumps(listed))
        mine = [t for t in listed if t["agent_id"] == self.pid][0]
        self.assertEqual(mine["status"], "active")
        self.assertTrue(mine["prefix"].startswith("kr1."))
        self.assertTrue(mine["expires"])  # 180-day default, not forever
        # Audit never carries the secret either.
        self.r.token_rotate(self.owner, self.pid)
        audit = json.dumps(self.r.audit_log(self.owner))
        self.assertNotIn(self.ptok.split(".", 2)[2], audit)
        self.assertIn("token_rotate", audit)

    def test_rotate_default_kills_old_immediately(self):
        out = self.r.token_rotate(self.owner, self.pid)
        self.assertEqual(out["grace_seconds"], 0)
        with self.assertRaises(PermissionError):
            self.r.auth(self.ptok)
        self.assertEqual(self.r.auth(out["token"])["id"], self.pid)
        # Legacy column cleared: a downgrade cannot resurrect it.
        self.assertEqual(self.r.db.execute(
            "SELECT token_hash FROM agents WHERE id=?",
            (self.pid,)).fetchone()[0], "")

    def test_grace_window_only_when_asked_and_bounded(self):
        out = self.r.token_rotate(self.owner, self.pid, grace_seconds=3600)
        self.assertEqual(self.r.auth(self.ptok)["id"], self.pid)  # overlap
        self.assertEqual(self.r.auth(out["token"])["id"], self.pid)
        old = out["superseded"][0]
        self.assertEqual([t["status"] for t in self.r.token_list(self.owner)
                          if t["token_id"] == old], ["grace"])
        self.r.db.execute("UPDATE agent_tokens SET grace_until=? WHERE id=?",
                          (int(time.time()) - 1, old))
        self.r.db.commit()
        with self.assertRaises(PermissionError):  # grace over = dead
            self.r.auth(self.ptok)
        for bad in (-1, 24 * 3600 + 1, True, "60"):
            with self.assertRaises(ValueError):
                self.r.token_rotate(self.owner, self.pid, grace_seconds=bad)

    def test_grace_never_extends_and_revoke_beats_grace(self):
        out = self.r.token_rotate(self.owner, self.pid, grace_seconds=60)
        old = out["superseded"][0]
        until = self.r.db.execute(
            "SELECT grace_until FROM agent_tokens WHERE id=?",
            (old,)).fetchone()[0]
        self.r.token_rotate(self.owner, self.pid, grace_seconds=86400)
        self.assertLessEqual(self.r.db.execute(
            "SELECT grace_until FROM agent_tokens WHERE id=?",
            (old,)).fetchone()[0], until)
        self.r.token_revoke(self.owner, old)
        with self.assertRaises(PermissionError):
            self.r.auth(self.ptok)

    def test_revoke_one_and_revoke_all(self):
        extra = self.r.token_issue(self.owner, self.pid, "session", "phone")
        self.r.token_revoke(self.owner, extra["token_id"])
        with self.assertRaises(PermissionError):
            self.r.auth(extra["token"])
        self.assertEqual(self.r.auth(self.ptok)["id"], self.pid)
        again = self.r.token_issue(self.owner, self.pid, "runner")
        self.assertEqual(self.r.token_revoke_all(
            self.owner, self.pid)["revoked"], 2)
        for tok in (self.ptok, again["token"]):
            with self.assertRaises(PermissionError):
                self.r.auth(tok)

    def test_owner_only_and_no_self_lockout(self):
        for call in (lambda: self.r.token_rotate(self.partner, self.pid),
                     lambda: self.r.token_issue(self.partner, self.pid),
                     lambda: self.r.token_revoke_all(self.partner, self.pid),
                     lambda: self.r.token_list(self.partner),
                     lambda: self.r.token_revoke(
                         self.partner, self.ptok.split(".")[1])):
            with self.assertRaises(PermissionError):
                call()
        forged = dict(self.partner, role="owner")  # DB re-check wins
        with self.assertRaises(PermissionError):
            self.r.token_rotate(forged, self.pid)
        with self.assertRaises(PermissionError):  # last owner token
            self.r.token_revoke(self.owner, self.otok.split(".")[1])
        with self.assertRaises(PermissionError):
            self.r.token_revoke_all(self.owner, self.owner["id"])
        out = self.r.token_rotate(self.owner, self.owner["id"])
        with self.assertRaises(PermissionError):
            self.r.auth(self.otok)
        self.assertEqual(self.r.auth(out["token"])["role"], "owner")

    def test_expiry_and_last_used(self):
        out = self.r.token_issue(self.owner, self.pid, "session",
                                 expires_days=1)
        self.r.db.execute("UPDATE agent_tokens SET last_used=0 WHERE id=?",
                          (out["token_id"],))
        self.r.db.commit()
        self.r.auth(out["token"])
        mine = [t for t in self.r.token_list(self.owner)
                if t["token_id"] == out["token_id"]][0]
        self.assertGreater(mine["last_used"], 0)
        self.r.db.execute("UPDATE agent_tokens SET expires=? WHERE id=?",
                          (int(time.time()) - 1, out["token_id"]))
        self.r.db.commit()
        with self.assertRaises(PermissionError):
            self.r.auth(out["token"])
        never = self.r.token_issue(self.owner, self.pid, expires_days=0)
        self.assertEqual(never["expires"], 0)  # explicit choice only
        with self.assertRaises(ValueError):
            self.r.token_issue(self.owner, self.pid, expires_days=731)
        with self.assertRaises(ValueError):
            self.r.token_issue(self.owner, self.pid, kind="admin")

    def test_constant_time_compare_is_the_path(self):
        real = hmac.compare_digest
        with mock.patch.object(tokens_mod.hmac, "compare_digest",
                               wraps=real) as spy:
            self.r.auth(self.ptok)
            self.assertTrue(spy.called)
            spy.reset_mock()
            with self.assertRaises(PermissionError):  # unknown id too
                self.r.auth("kr1.deadbeefdeadbeef.synthetic-secret")
            self.assertTrue(spy.called)
        # Right id, wrong secret; and a tampered id -- same flat error.
        tid = self.ptok.split(".")[1]
        for bad in (f"kr1.{tid}.wrong-secret", "", None, 42, "x" * 300):
            with self.assertRaises(PermissionError):
                self.r.auth(bad)

    def test_legacy_token_backfilled_then_rotatable(self):
        r = Room(":memory:")
        legacy = "synthetic-legacy-token-value"
        r.db.execute(
            "INSERT INTO agents(id,name,role,capabilities,token_hash,"
            "paused,revoked,last_heartbeat,created,kind,email_norm) "
            "VALUES('a1','oldbot','builder','[]',?,0,0,0,1,'ai','')",
            (hashlib.sha256(legacy.encode()).hexdigest(),))
        r.db.execute(
            "INSERT INTO agents(id,name,role,capabilities,token_hash,"
            "paused,revoked,last_heartbeat,created,kind,email_norm) "
            "VALUES('o1','owner','owner','[]','',0,0,0,1,'human','')")
        r.db.commit()
        tokens_mod.ensure(r)  # what Room.__init__ runs on open
        self.assertEqual(r.auth(legacy)["id"], "a1")  # nothing breaks
        owner = r._agent("o1")
        listed = r.token_list(owner, "a1")
        self.assertTrue(listed[0]["token_id"].startswith("legacy-"))
        self.assertEqual(listed[0]["expires"], 0)
        out = r.token_rotate(owner, "a1")
        with self.assertRaises(PermissionError):
            r.auth(legacy)
        self.assertEqual(r.auth(out["token"])["id"], "a1")

    def test_revoked_agent_gets_no_tokens_and_dispatch_wiring(self):
        out = dispatch(self.r, self.otok, "token_list", {})
        self.assertTrue(out)
        with self.assertRaises(PermissionError):
            dispatch(self.r, self.ptok, "token_rotate",
                     {"agent_id": self.pid})
        self.r.revoke_agent(self.owner, self.pid)
        with self.assertRaises(PermissionError):
            self.r.auth(self.ptok)
        with self.assertRaises(PermissionError):
            self.r.token_issue(self.owner, self.pid)

    def test_auth_failure_rate_limit_per_client(self):
        limiter = RateLimiter({"default": (1000, 60),
                               "auth_failure": (3, 60)})
        for i in range(3):
            with self.assertRaises(PermissionError) as e:
                dispatch(self.r, f"guess-{i}", "whoami", {},
                         limiter=limiter, client_key="1.2.3.4")
            self.assertEqual(str(e.exception), "bad or revoked token")
        with self.assertRaises(PermissionError) as e:
            dispatch(self.r, "guess-again", "whoami", {},
                     limiter=limiter, client_key="1.2.3.4")
        self.assertIn("rate limit", str(e.exception))
        # A working partner on another client is untouched.
        self.assertEqual(dispatch(self.r, self.ptok, "whoami", {},
                                  limiter=limiter,
                                  client_key="5.6.7.8")["agent_id"],
                         self.pid)

    def test_webhook_secret_overlap_bounded(self):
        self.r.create_room(self.owner, "ops")
        self.r.add_member(self.owner, "ops", self.pid)
        raw = json.dumps({"action": "opened",
                          "repository": {"full_name": "owner/KevoRoom"},
                          "pull_request": {"number": 1, "title": "Synthetic",
                                           "merged": False,
                                           "html_url": "https://github.com/owner/KevoRoom/pull/1"}}).encode()

        def headers(secret, delivery):
            sig = "sha256=" + hmac.new(secret.encode(), raw,
                                       hashlib.sha256).hexdigest()
            return {"X-Hub-Signature-256": sig, "X-GitHub-Event": "pull_request",
                     "X-GitHub-Delivery": delivery}
        env = {"KEVOROOM_GITHUB_WEBHOOK_SECRET": "new-synthetic",
               "KEVOROOM_GITHUB_WEBHOOK_ROOM": "ops",
               "KEVOROOM_GITHUB_WEBHOOK_AGENT_ID": self.pid}
        with self.assertRaises(PermissionError):  # default: old is dead
            handle_github_webhook(self.r, raw, headers("old-synthetic", "d1"),
                                  env)
        now = int(time.time())
        overlap = dict(env, KEVOROOM_GITHUB_WEBHOOK_SECRET_PREVIOUS="old-synthetic",
                       KEVOROOM_GITHUB_WEBHOOK_SECRET_PREVIOUS_UNTIL=str(now + 3600))
        self.assertTrue(handle_github_webhook(
            self.r, raw, headers("old-synthetic", "d2"), overlap))
        for until in (now - 1, now + 25 * 3600):  # past / forgotten
            bad = dict(overlap, KEVOROOM_GITHUB_WEBHOOK_SECRET_PREVIOUS_UNTIL=str(until))
            with self.assertRaises(PermissionError):
                handle_github_webhook(self.r, raw,
                                      headers("old-synthetic", "d3"), bad)


    def test_cli_rotate_is_the_exposed_key_flow(self):
        import contextlib, io, tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            db = str(Path(d) / "room.db")
            r = Room(db)
            r.register_agent("owner", "owner")
            bot = r.register_agent("bot", "builder", ["read"])
            r.db.close()  # Windows: no open handle at cleanup
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(tokens_mod.main(
                    ["--db", db, "rotate", "--agent", "bot"]), 0)
            result = json.loads(out.getvalue())
            fresh = Room(db)
            with self.assertRaises(PermissionError):  # old dead at once
                fresh.auth(bot["token"])
            self.assertEqual(fresh.auth(result["token"])["name"], "bot")
            fresh.db.close()
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                tokens_mod.main(["webhook-secret"])
            self.assertTrue(json.loads(out.getvalue())["webhook_secret"])


    def test_review_fixes_expired_dead_and_owner_grace_lockout(self):
        exp = self.r.token_issue(self.owner, self.pid, expires_days=1)
        self.r.db.execute("UPDATE agent_tokens SET expires=? WHERE id=?",
                          (int(time.time()) - 10, exp["token_id"]))
        self.r.db.commit()
        self.r.token_revoke_all(self.owner, self.pid)
        self.assertEqual(self.r.db.execute(
            "SELECT revoked FROM agent_tokens WHERE id=?",
            (exp["token_id"],)).fetchone()[0], 1)  # no clock rollback
        out = self.r.token_rotate(self.owner, self.owner["id"],
                                  grace_seconds=3600)
        with self.assertRaises(PermissionError):
            # Only the grace token would remain: lockout on a timer.
            self.r.token_revoke(self.owner, out["token_id"])


class HostOrigin(unittest.TestCase):
    def test_parse_host_canonical_only(self):
        self.assertEqual(parse_host("LocalHost:8765"), ("localhost", 8765))
        self.assertEqual(parse_host("[0:0:0:0:0:0:0:1]:8765"), ("::1", 8765))
        self.assertEqual(parse_host("room.example"), ("room.example", None))
        for bad in ("2130706433", "0x7f000001", "0177.0.0.1", "127.1",
                    "user@localhost", "localhost/x", "localhost.",
                    "local_host", "localhost:0", "localhost:99999",
                    "localhost:abc", "::1", "", " localhost",
                    "localhost:8765:1", "exämple.com", "*"):
            with self.assertRaises(ValueError, msg=bad):
                parse_host(bad)

    def test_policy_config_fails_closed(self):
        with self.assertRaises(ValueError):
            WebPolicy({"KEVOROOM_ALLOWED_HOSTS": "*.example.com"})
        with self.assertRaises(ValueError):
            WebPolicy({"KEVOROOM_ALLOWED_ORIGINS": "*"})
        with self.assertRaises(ValueError):
            WebPolicy({"KEVOROOM_ALLOWED_ORIGINS": "https://x.example/path"})
        p = WebPolicy({"KEVOROOM_ALLOWED_HOSTS": "room.example:443"})
        self.assertTrue(p.host_allowed("room.example", 443))
        self.assertFalse(p.host_allowed("room.example", 8765))
        self.assertFalse(p.host_allowed("evilroom.example", 443))
        self.assertFalse(p.host_allowed("room.example.evil.com", 443))


    def test_review_fixes_webhook_exempt_and_port_exact(self):
        class H(dict):
            def get_all(self, name):
                return [self[name]] if name in self else []
        p = WebPolicy({})
        # Signed webhook: Host checked, Origin genuinely exempt.
        self.assertIsNone(p.check("POST", "/webhooks/github", H(
            Host="localhost:8765", Origin="https://evil.example")))
        self.assertIsNone(p.check("POST", "/webhooks/github", H(
            Host="localhost:8765", Origin="null")))
        with self.assertRaises(PermissionError):
            p.check("POST", "/webhooks/github", H(Host="evil.example"))
        # Explicit :80 is not :443; a bare tunnel Host still works.
        with self.assertRaises(PermissionError):
            p.check("POST", "/api/whoami", H(
                Host="localhost:80", Origin="https://localhost"),
                has_bearer=True)
        p.check("POST", "/api/whoami", H(
            Host="localhost", Origin="https://localhost"),
            has_bearer=True)


class HttpBoundary(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        o = self.r.register_agent("owner", "owner")
        self.otok = o["token"]
        self.srv = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            make_handler(self.r, policy=WebPolicy({
                "KEVOROOM_ALLOWED_HOSTS": "room.example",
                "KEVOROOM_ALLOWED_ORIGINS": "https://app.example"})))
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.shutdown)

    def call(self, method, path, headers=None, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        for k, v in (headers or {}).items():
            c.putheader(k, v)
        data = json.dumps(body).encode() if body is not None else b""
        if body is not None:
            c.putheader("Content-Length", str(len(data)))
            c.putheader("Content-Type", "application/json")
        c.endheaders(data)
        resp = c.getresponse()
        out = resp.read()
        c.close()
        return resp.status, dict(resp.getheaders()), out

    def test_host_allowlist_and_rebinding(self):
        good = {"Host": f"127.0.0.1:{self.port}"}
        self.assertEqual(self.call("GET", "/health", good)[0], 200)
        self.assertEqual(self.call(
            "GET", "/health", {"Host": f"localhost:{self.port}"})[0], 200)
        self.assertEqual(self.call(
            "GET", "/health", {"Host": "room.example"})[0], 200)
        # Rebinding hostname, lookalikes, numeric encodings, no Host.
        for host in ("evil.example", "127.0.0.1.evil.example",
                     "2130706433", "0x7f000001", "0177.0.0.1",
                     "localhost.evil.example"):
            status, _, body = self.call("GET", "/health", {"Host": host})
            self.assertEqual(status, 403, host)
            self.assertIn(b"host not allowed", body)
        self.assertEqual(self.call("GET", "/health", {})[0], 403)
        # Forwarded host ignored unless explicitly trusted.
        self.assertEqual(self.call("GET", "/health", {
            "Host": "evil.example",
            "X-Forwarded-Host": "127.0.0.1"})[0], 403)

    def test_origin_rules_and_partner_api(self):
        host = f"127.0.0.1:{self.port}"
        bearer = {"Host": host, "Authorization": f"Bearer {self.otok}"}
        # Non-browser partner: Bearer, no Origin -- still works.
        status, headers, _ = self.call("POST", "/api/whoami", bearer, {})
        self.assertEqual(status, 200)
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        # Same-origin browser (the PWA).
        self.assertEqual(self.call("POST", "/api/whoami", dict(
            bearer, Origin=f"http://{host}"), {})[0], 200)
        # Cross-origin, another local app, null origin, bad referer.
        for extra in ({"Origin": "https://evil.example"},
                      {"Origin": "http://127.0.0.1:9999"},
                      {"Origin": "null"},
                      {"Referer": "https://evil.example/page"}):
            self.assertEqual(self.call(
                "POST", "/api/whoami", dict(bearer, **extra), {})[0],
                403, extra)
        # No Origin and no Bearer: body-token and bare POSTs refused.
        self.assertEqual(self.call(
            "POST", "/api/whoami", {"Host": host},
            {"token": self.otok})[0], 403)
        self.assertEqual(self.call(
            "POST", "/mcp", {"Host": host},
            {"method": "tools/list"})[0], 403)
        # A Bearer shape is not auth: junk token gets no tools/list.
        self.assertEqual(self.call(
            "POST", "/mcp", {"Host": host,
                             "Authorization": "Bearer junk"},
            {"method": "tools/list"})[0], 403)
        self.assertEqual(self.call(
            "POST", "/mcp", bearer, {"method": "tools/list"})[0], 200)
        # WebSocket upgrade: no such surface, refused outright.
        self.assertEqual(self.call("GET", "/health", {
            "Host": host, "Upgrade": "websocket",
            "Origin": "https://evil.example"})[0], 403)

    def test_cors_exact_origin_only(self):
        host = f"127.0.0.1:{self.port}"
        status, headers, _ = self.call("OPTIONS", "/api/whoami", {
            "Host": host, "Origin": "https://app.example"})
        self.assertEqual(status, 204)
        self.assertEqual(headers["Access-Control-Allow-Origin"],
                         "https://app.example")
        self.assertNotIn("Access-Control-Allow-Credentials", headers)
        self.assertEqual(self.call("OPTIONS", "/api/whoami", {
            "Host": host, "Origin": "https://evil.example"})[0], 403)
        status, headers, _ = self.call("POST", "/api/whoami", {
            "Host": host, "Origin": "https://app.example",
            "Authorization": f"Bearer {self.otok}"}, {})
        self.assertEqual(status, 200)
        self.assertEqual(headers["Access-Control-Allow-Origin"],
                         "https://app.example")

    def test_bootstrap_still_works_then_closes(self):
        r = Room(":memory:")
        srv = ThreadingHTTPServer(("127.0.0.1", 0),
                                  make_handler(r, policy=WebPolicy({})))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        port = srv.server_address[1]
        old, self.port = self.port, port
        try:
            status, _, body = self.call(
                "POST", "/api/register_agent", {"Host": f"localhost:{port}"},
                {"args": {"name": "owner", "role": "owner"}})
            self.assertEqual(status, 200, body)
            self.assertIn("token", json.loads(body))
            # Once an owner exists the no-Origin/no-Bearer door closes.
            self.assertEqual(self.call(
                "POST", "/api/register_agent", {"Host": f"localhost:{port}"},
                {"args": {"name": "x"}})[0], 403)
            # A rebinding host cannot bootstrap either (fresh room logic
            # is covered by the host check running first).
            self.assertEqual(self.call(
                "POST", "/api/register_agent", {"Host": "evil.example"},
                {"args": {"name": "x"}})[0], 403)
        finally:
            self.port = old

    def test_trusted_forwarded_only_when_configured(self):
        p = WebPolicy({"KEVOROOM_TRUST_FORWARDED": "1",
                       "KEVOROOM_ALLOWED_HOSTS": "room.example"})

        class H(dict):
            def get_all(self, name):
                return [self[name]] if name in self else []
        p.check("GET", "/health", H(Host="127.0.0.1:8765",
                                    **{"X-Forwarded-Host": "room.example"}))
        with self.assertRaises(PermissionError):  # still allowlisted
            p.check("GET", "/health", H(
                Host="127.0.0.1:8765",
                **{"X-Forwarded-Host": "evil.example"}))
        class Dup:
            def get_all(self, name):
                return ["127.0.0.1", "evil.example"] if name == "Host" else []
        with self.assertRaises(PermissionError):  # duplicate Host
            WebPolicy({}).check("GET", "/health", Dup())
        with self.assertRaises(PermissionError):  # no chains
            p.check("GET", "/health", H(
                Host="127.0.0.1:8765",
                **{"X-Forwarded-Host": "room.example, evil.example"}))


if __name__ == "__main__":
    unittest.main()
