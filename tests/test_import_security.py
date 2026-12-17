"""Upload/import + HTTP body security (Dec 17, 2026).

There is no file upload to secure: these tests pin that invariant
(JSON only, unknown routes and write methods refused) and cover the
real surfaces -- HTTP body framing/parsing, bot public.read URLs,
local backup files, and the personal-name identifier rename with its
shape-based migration. Generated fixtures only, no network beyond
loopback.
"""
import hashlib, hmac, json, os, socket, sqlite3, tempfile, threading
import time, unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

from kevoroom import Room
from kevoroom.hardening import (RateLimiter, WebPolicy, backup_database,
                                restore_database, verify_backup)
from kevoroom.imports import check_public_https_url, loads_bounded
from kevoroom.server import handle_github_webhook, make_handler

POSIX = os.name == "posix"


def symlink_or_skip(test, link, target):
    try:
        link.symlink_to(target)
    except OSError:
        test.skipTest("symlinks not available here")


class BoundedJson(unittest.TestCase):
    def test_normal_and_brackets_inside_strings(self):
        self.assertEqual(loads_bounded(b'{"a": [1, 2.5, "[{{]]", null]}'),
                         {"a": [1, 2.5, "[{{]]", None]})
        self.assertEqual(loads_bounded('{"a": "\\"[{", "b": true}'),
                         {"a": '"[{', "b": True})
        deep_ok = ("[" * 32 + "]" * 32).encode()
        self.assertIsInstance(loads_bounded(deep_ok), list)

    def test_refusals_are_value_errors(self):
        cases = [
            b'{"a": NaN}', b'{"a": Infinity}', b'{"a": -Infinity}',
            b'{"a": 1e999}',                      # overflowing float
            b'{"a": 1, "a": 2}',                  # duplicate key
            ("[" * 33 + "]" * 33).encode(),       # depth
            ("[" * 100_000).encode(),             # depth, before parser
            json.dumps([0] * 60_000).encode(),    # node cap
            b'{"a": ' + b"9" * 5000 + b"}",       # huge int
            b"\xff\xfe{}",                        # not utf-8
            b"{}",                                # placeholder, replaced
        ]
        cases[-1] = b'{"a": "' + b"x" * 100 + b'"}'
        for raw in cases[:-1]:
            with self.assertRaises(ValueError, msg=raw[:40]):
                loads_bounded(raw)
        with self.assertRaises(ValueError):
            loads_bounded(cases[-1], max_bytes=50)


class HttpBody(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        self.token = self.r.register_agent("owner", "owner")["token"]
        self.port = self._serve()

    def _serve(self, room=None, limiter=None, deadline=None):
        handler = make_handler(room or self.r, limiter=limiter,
                               policy=WebPolicy({}))
        if deadline is not None:
            handler.body_deadline = deadline
        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=srv.serve_forever, args=(0.05,),
                         daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return srv.server_address[1]

    def raw(self, request, port=None, shutdown_write=False):
        with socket.create_connection(("127.0.0.1", port or self.port),
                                      5) as s:
            s.sendall(request if isinstance(request, bytes)
                      else request.encode())
            if shutdown_write:
                s.shutdown(socket.SHUT_WR)
            s.settimeout(5)
            chunks = []
            try:
                while True:
                    chunk = s.recv(65536)
                    if not chunk:
                        break
                    chunks.append(chunk)
                    if b"\r\n\r\n" in b"".join(chunks) and not shutdown_write:
                        head, _, body = b"".join(chunks).partition(b"\r\n\r\n")
                        if b"Connection: close" not in head and body:
                            break  # keep-alive reply is complete enough
            except (socket.timeout, ConnectionError):
                pass
            return b"".join(chunks)

    def post(self, body=b'{"args":{}}', path="/api/whoami", extra="",
             token=None, ctype="Content-Type: application/json\r\n",
             port=None):
        auth = f"Authorization: Bearer {token or self.token}\r\n"
        head = (f"POST {path} HTTP/1.1\r\nHost: 127.0.0.1\r\n{auth}"
                f"{ctype}Content-Length: {len(body)}\r\n{extra}\r\n")
        return self.raw(head.encode() + body, port=port)

    def status(self, response):
        return int(response.split(b" ", 2)[1])

    def test_normal_requests_still_work(self):
        self.assertEqual(self.status(self.post()), 200)
        # No Content-Type at all: plain partners keep working.
        self.assertEqual(self.status(self.post(ctype="")), 200)
        self.assertEqual(self.status(self.post(
            ctype="Content-Type: application/json; charset=utf-8\r\n")), 200)
        mcp = json.dumps({"method": "tools/list", "params": {}}).encode()
        self.assertEqual(self.status(self.post(mcp, path="/mcp")), 200)

    def test_no_upload_invariant(self):
        multipart = self.post(
            b"--x\r\nContent-Disposition: form-data; "
            b'name="f"; filename="a.png"\r\n\r\nPNG\r\n--x--\r\n',
            ctype="Content-Type: multipart/form-data; boundary=x\r\n")
        self.assertEqual(self.status(multipart), 400)
        self.assertEqual(self.status(self.post(
            b"\x89PNG", ctype="Content-Type: image/png\r\n")), 400)
        self.assertEqual(self.status(self.post(
            extra="Content-Encoding: gzip\r\n")), 400)
        # Unknown route: 404 without parsing the (invalid) body.
        self.assertEqual(self.status(self.post(
            b"not json", path="/upload")), 404)
        put = self.raw("PUT /api/whoami HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                       "Content-Length: 2\r\n\r\n{}")
        self.assertEqual(self.status(put), 405)

    def test_framing_and_parser_refusals(self):
        dup = (f"POST /api/whoami HTTP/1.1\r\nHost: 127.0.0.1\r\n"
               f"Authorization: Bearer {self.token}\r\n"
               "Content-Type: application/json\r\n"
               "Content-Length: 2\r\nContent-Length: 2\r\n\r\n{}")
        self.assertEqual(self.status(self.raw(dup)), 400)
        for body in (b'{"args": {"x": NaN}}',
                     b'{"args": ' + b"[" * 40 + b"]" * 40 + b"}",
                     b'{"args": {}, "args": {}}'):
            self.assertEqual(self.status(self.post(body)), 400, body[:30])
        # Short body: peer ends the stream early.
        short = (f"POST /api/whoami HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                 f"Authorization: Bearer {self.token}\r\n"
                 "Content-Type: application/json\r\n"
                 "Content-Length: 100\r\n\r\n{}")
        self.assertEqual(self.status(
            self.raw(short, shutdown_write=True)), 400)

    def test_auth_and_rate_limit_before_parse(self):
        # Bad Bearer + unparseable body = 403, not 400: auth ran first.
        self.assertEqual(self.status(self.post(
            b"{{{ not json", token="fake-wrong")), 403)
        port = self._serve(limiter=RateLimiter(
            {"default": (1000, 60), "body": (2, 60),
             "auth_failure": (1000, 60)}))
        self.assertEqual(self.status(self.post(b"nope", port=port)), 400)
        self.assertEqual(self.status(self.post(b"nope", port=port)), 400)
        # Third unparseable body never reaches the parser.
        self.assertEqual(self.status(self.post(b"nope", port=port)), 429)

    def test_slow_drip_hits_the_body_deadline(self):
        port = self._serve(deadline=0.3)
        with socket.create_connection(("127.0.0.1", port), 5) as s:
            s.sendall((f"POST /api/whoami HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                       f"Authorization: Bearer {self.token}\r\n"
                       "Content-Type: application/json\r\n"
                       "Content-Length: 100\r\n\r\n{").encode())
            s.settimeout(5)
            started = time.monotonic()
            try:
                closed = s.recv(4096) == b""
            except ConnectionError:  # Windows may reset instead of FIN
                closed = True
            self.assertTrue(closed)  # server closed it
            self.assertLess(time.monotonic() - started, 4)

    def test_bootstrap_registration_still_works(self):
        port = self._serve(room=Room(":memory:"))
        body = json.dumps({"args": {"name": "owner"}}).encode()
        self.assertEqual(self.status(self.post(
            body, path="/api/register_agent",
            token="dummy-not-real", port=port)), 200)

    def test_webhook_payload_gets_the_same_caps(self):
        secret = "fake-webhook"
        env = {"KEVOROOM_GITHUB_WEBHOOK_SECRET": secret,
               "KEVOROOM_GITHUB_WEBHOOK_ROOM": "ops",
               "KEVOROOM_GITHUB_WEBHOOK_AGENT_ID": "x"}
        for raw in (b'{"a": NaN}', b"[" * 40 + b"]" * 40, b"[1, 2]"):
            sig = "sha256=" + hmac.new(secret.encode(), raw,
                                       hashlib.sha256).hexdigest()
            headers = {"X-Hub-Signature-256": sig,
                       "X-GitHub-Event": "ping", "X-GitHub-Delivery": "d1"}
            with self.assertRaises(ValueError, msg=raw[:20]):
                handle_github_webhook(self.r, raw, headers, environ=env)


class PublicReadUrl(unittest.TestCase):
    def test_gate(self):
        for url in ("https://example.com/", "https://8.8.8.8/x",
                    "https://sub.example.co.uk:443/a?b=1",
                    "https://[2606:4700:4700::1111]/dns"):
            self.assertEqual(check_public_https_url(url), url)
        for url in ("https://127.0.0.1", "https://[::1]/",
                    "https://10.0.0.1", "https://172.16.0.5",
                    "https://192.168.1.1", "https://169.254.169.254/latest",
                    "https://0.0.0.0", "https://user:pw@example.com",
                    "https://example.com:8443", "https://localhost",
                    "https://2130706433", "https://0x7f000001",
                    "https://0177.0.0.1", "https://127.1",
                    "https://intranet", "https://a.local",
                    "https://a.internal", "http://example.com",
                    "https://example.com/a b", "https://", ""):
            with self.assertRaises(ValueError, msg=url):
                check_public_https_url(url)

    def test_bot_call_gate_uses_it(self):
        from kevoroom.bots import _check_call
        definition = {"tools": ["public.read"], "room": "ops"}
        ok = _check_call(definition, {"tool": "public.read",
                                      "args": {"url": "https://example.com/"}})
        self.assertEqual(ok["tool"], "public.read")
        with self.assertRaises(ValueError):
            _check_call(definition, {"tool": "public.read",
                                     "args": {"url": "https://127.0.0.1:8765/"}})


class BackupFiles(unittest.TestCase):
    def _crafted(self, directory, ddl):
        db_path = Path(directory) / "crafted.db"
        db = sqlite3.connect(db_path)
        db.execute("CREATE TABLE t(x)")
        try:
            db.execute(ddl)
        except sqlite3.OperationalError:
            db.close()
            self.skipTest(f"sqlite build lacks this feature: {ddl[:30]}")
        db.commit(); db.close()
        manifest = {"format": 1, "created": 0, "integrity": "ok",
                    "sha256": hashlib.sha256(db_path.read_bytes()).hexdigest(),
                    "tables": {"t": 0}}
        Path(str(db_path) + ".manifest.json").write_text(json.dumps(manifest))
        return db_path

    def test_crafted_triggers_views_virtual_tables_refused(self):
        for ddl in ("CREATE TRIGGER tr AFTER INSERT ON t BEGIN "
                    "UPDATE t SET x=1; END",
                    "CREATE VIEW v AS SELECT * FROM t",
                    "CREATE VIRTUAL TABLE vt USING fts5(x)"):
            with tempfile.TemporaryDirectory() as d:
                crafted = self._crafted(d, ddl)
                with self.assertRaises(ValueError, msg=ddl[:30]):
                    verify_backup(crafted)
                with self.assertRaises(ValueError, msg=ddl[:30]):
                    restore_database(crafted, Path(d) / "out.db")
                self.assertFalse((Path(d) / "out.db").exists())

    def test_manifest_shape_and_size(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "room.db"
            room = Room(str(src)); room.db.close()
            backup = Path(d) / "backup.db"
            backup_database(src, backup)
            self.assertEqual(verify_backup(backup)["format"], 1)
            manifest = Path(str(backup) + ".manifest.json")
            manifest.write_text("[1, 2, 3]")
            with self.assertRaises(ValueError):
                verify_backup(backup)
            manifest.write_text('{"pad": "' + "x" * 1_100_000 + '"}')
            with self.assertRaises(ValueError):
                verify_backup(backup)

    def test_quoted_table_name_and_odd_path(self):
        with tempfile.TemporaryDirectory() as d:
            name = 'room?mode=rw#x.db' if POSIX else "room.db"
            src = Path(d) / name
            db = sqlite3.connect(src)
            db.execute('CREATE TABLE "a""b"(x)')
            db.execute('INSERT INTO "a""b" VALUES (1)')
            db.commit(); db.close()
            backup = Path(d) / "backup.db"
            manifest = backup_database(src, backup)
            self.assertEqual(manifest["tables"], {'a"b': 1})
            self.assertEqual(verify_backup(backup)["tables"], {'a"b': 1})

    def test_encrypted_backup_symlink_header_and_mode(self):
        from kevoroom.encrypted_backup import (MAGIC, decrypt_backup,
                                               encrypt_backup)
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            src = d / "room.db"; src.write_bytes(b"rows")
            victim = d / "victim.txt"
            link = d / "out.enc"
            symlink_or_skip(self, link, victim)  # dangling
            with self.assertRaises(ValueError):
                encrypt_backup(src, link, "correct horse")
            self.assertFalse(victim.exists())
            enc = d / "room.enc"
            encrypt_backup(src, enc, "correct horse")
            out_link = d / "out.db"
            symlink_or_skip(self, out_link, victim)
            with self.assertRaises(ValueError):
                decrypt_backup(enc, out_link, "correct horse")
            self.assertFalse(victim.exists())
            out = d / "plain.db"
            decrypt_backup(enc, out, "correct horse")
            self.assertEqual(out.read_bytes(), b"rows")
            if POSIX:
                self.assertEqual(out.stat().st_mode & 0o777, 0o600)
                self.assertEqual(enc.stat().st_mode & 0o777, 0o600)
            import base64
            bad_headers = [
                {"salt": base64.b64encode(b"s" * 64).decode(),
                 "nonce": base64.b64encode(b"n" * 12).decode()},
                {"salt": base64.b64encode(b"s" * 16).decode(),
                 "nonce": base64.b64encode(b"n" * 3).decode()},
                {"pad": "x" * 5000},
            ]
            for i, header in enumerate(bad_headers):
                bad = d / f"bad{i}.enc"
                bad.write_bytes(MAGIC + json.dumps(header).encode()
                                + b"\n" + b"c" * 32)
                with self.assertRaises(ValueError, msg=str(i)):
                    decrypt_backup(bad, d / f"bad{i}.db", "correct horse")

    def test_gate_patch_file_symlink_refused(self):
        from kevoroom.gate import execute_local
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            victim = d / "victim.txt"; victim.write_text("keep\n")
            symlink_or_skip(self, d / ".kevo-gate-conflict.patch", victim)
            manifest = {"claimed": "abc12345", "kind": "conflict_resolve",
                        "branch": "kevo/feature", "target_branch": "main",
                        "payload": {"patch": "diff --git a/a b/a\n"}}
            fake = lambda argv, path: "kevo/feature\n" \
                if "--show-current" in argv else ""
            with self.assertRaises(ValueError):
                execute_local(manifest, d, push=False, run_argv=fake)
            self.assertEqual(victim.read_text(), "keep\n")


class ImportForms(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        o = self.r.register_agent("owner", "owner")
        self.owner = self.r.auth(o["token"])
        self.r.create_room(self.owner, "ops")

    def test_message_caps(self):
        self.r.post_message(self.owner, "ops", "x" * 32_000)
        with self.assertRaises(ValueError):
            self.r.post_message(self.owner, "ops", "x" * 32_001)
        with self.assertRaises(ValueError):
            self.r.post_message(self.owner, "ops", "hi", kind="k" * 65)
        with self.assertRaises(ValueError):
            self.r.post_message(self.owner, "ops", {"not": "text"})

    def test_desk_non_dict_step_is_value_error(self):
        from kevoroom.desk import workflow_export, workflow_import_preview
        for payload in ({"name": "W", "steps": ["nope"]},
                        {"name": "W", "steps": [None]}, "nope"):
            with self.assertRaises(ValueError, msg=repr(payload)[:40]):
                workflow_export(payload)
        with self.assertRaises(ValueError):
            workflow_import_preview({"name": "W", "steps": [42]})

    def test_check_run_url_must_be_a_clean_url(self):
        def event(url, delivery):
            return self.r.github_event(self.owner, "ops", "check_run", {
                "action": "completed",
                "repository": {"full_name": "o/r"},
                "check_run": {"name": "test", "conclusion": "success",
                              "html_url": url, "pull_requests": []}},
                delivery)
        self.assertTrue(event(
            "https://github.com/o/r/actions/runs/1/job/2", "c1")["ok"])
        for i, url in enumerate((
                'https://github.com/o/r/"><script>',
                "https://github.com/o/r/a b",
                "https://github.com/o/r/\\evil")):
            with self.assertRaises(ValueError, msg=url):
                event(url, f"c{i + 2}")

    def test_connection_cap_closes_over_the_limit(self):
        from kevoroom.server import BoundedThreadingHTTPServer

        class Tiny(BoundedThreadingHTTPServer):
            max_connections = 1
        srv = Tiny(("127.0.0.1", 0), make_handler(self.r,
                                                  policy=WebPolicy({})))
        self.addCleanup(srv.server_close)
        self.assertTrue(srv._slots.acquire(blocking=False))
        client, server_end = socket.socketpair()
        self.addCleanup(client.close)
        srv.process_request(server_end, ("127.0.0.1", 1))
        try:
            self.assertEqual(client.recv(16), b"")  # closed, no thread
        except ConnectionError:
            pass

    def test_command_stream_deep_line_rejected_not_crash(self):
        from kevoroom.deskflow import CommandStream
        out = CommandStream().feed("[" * 1900 + "]" * 1900 + "\n")
        self.assertTrue(out["stopped"])
        ok = CommandStream().feed(
            '{"seq": 1, "verb": "observe", "args": {}}\n')
        self.assertEqual(len(ok["accepted"]), 1)

    def test_marketplace_adapter_list_caps(self):
        from kevoroom.marketplace import _validate_payload
        base = {"partner": "grok", "adapter_version": "1.0.0",
                "api_versions": ["1"], "capabilities": ["read"]}
        _validate_payload("adapter", dict(base))
        for field in ("api_versions", "capabilities"):
            with self.assertRaises(ValueError, msg=field):
                _validate_payload("adapter",
                                  dict(base, **{field: ["x"] * 65}))


class NameRename(unittest.TestCase):
    """Old values are exercised by shape only (a stand-in word), so
    the old personal-name strings never re-enter the repo."""

    def test_task_status_migrates_on_open(self):
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / "room.db")
            room = Room(path)
            o = room.register_agent("owner", "owner")
            owner = room.auth(o["token"])
            room.create_room(owner, "ops")
            room.db.execute(
                "INSERT INTO tasks(id,room_id,title,repo,status,created,"
                "updated,prompt_gate) SELECT 't1', id, 'Waiting', '', "
                "'Needs Someone', 1, 1, '' FROM rooms")
            room.db.commit(); room.db.close()
            room = Room(path)
            self.assertEqual(room.db.execute(
                "SELECT status FROM tasks WHERE id='t1'").fetchone()[0],
                "Needs User")
            owner = room.auth(o["token"])
            self.assertEqual(
                [t["title"] for t in room.digest(owner)["needs_user_tasks"]],
                ["Waiting"])
            room.db.close()

    def test_automation_action_alias_and_db_migration(self):
        from kevoroom import automation
        room = Room(":memory:")
        o = room.register_agent("owner", "owner")
        owner = room.auth(o["token"])
        room.create_room(owner, "ops")
        # A client still sending the old shape gets the new action.
        recipe = room.automation_create(owner, {
            "name": "nudge", "room": "ops", "trigger": "schedule",
            "trigger_config": {"interval_minutes": 60},
            "action": "notify_needs_someone", "action_config": {}})
        self.assertEqual(recipe["action"], "notify_needs_user")
        # Rows written by an old install migrate, snapshots included.
        room.db.execute("UPDATE automation_recipes "
                        "SET action='notify_needs_someone'")
        room.db.execute(
            "UPDATE automation_versions SET snapshot=?",
            (json.dumps({"action": "notify_needs_someone",
                         "name": "nudge"}),))
        room.db.commit()
        automation._ensure(room)
        self.assertEqual(room.db.execute(
            "SELECT action FROM automation_recipes").fetchone()[0],
            "notify_needs_user")
        snapshot = json.loads(room.db.execute(
            "SELECT snapshot FROM automation_versions").fetchone()[0])
        self.assertEqual(snapshot["action"], "notify_needs_user")

    def test_coordination_headings_and_sync_migration(self):
        from kevoroom import github_sync
        for heading in ("Needs User", "Needs Someone"):
            items = github_sync.parse_coordination(
                f"## {heading}\n- Decide the thing\n")
            self.assertEqual(items[0]["status"], "Needs User", heading)
        room = Room(":memory:")
        github_sync._ensure(room)
        room.db.execute(
            "INSERT INTO sync_items VALUES('k','task','a/b','r',NULL,"
            "NULL,'T','Needs Someone','p','h',1)")
        room.db.commit()
        github_sync._ensure(room)
        self.assertEqual(room.db.execute(
            "SELECT status FROM sync_items").fetchone()[0], "Needs User")


if __name__ == "__main__":
    unittest.main()
