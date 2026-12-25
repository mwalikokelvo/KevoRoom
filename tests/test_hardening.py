import hashlib, hmac, json, tempfile, threading, time, unittest
from pathlib import Path
from kevoroom import Room
from kevoroom.hardening import (RateLimiter, backup_database, restore_database,
                                verify_backup, verify_github_signature)
from kevoroom.server import dispatch, handle_github_webhook, start_scheduler
from kevoroom.prompting import GATE_TEMPLATE as GATE

class HardeningTest(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        o = self.r.register_agent("owner", "owner"); self.owner = self.r.auth(o["token"])
        self.otok = o["token"]
        b = self.r.register_agent("codex", "builder", ["read", "post", "claim"])
        self.codex = self.r.auth(b["token"]); self.codex_id = b["agent_id"]
        v = self.r.register_agent("kevo", "reviewer", ["read", "post", "verify"])
        self.kevo = self.r.auth(v["token"])
        n = self.r.register_agent("guest", "member", ["read", "post"])
        self.guest = self.r.auth(n["token"]); self.guest_id = n["agent_id"]
        self.r.create_room(self.owner, "ops")
        for aid in (self.codex_id, v["agent_id"], self.guest_id):
            self.r.add_member(self.owner, "ops", aid)

    def test_capability_enforcement_claim_verify(self):
        t = self.r.create_task(self.owner, "ops", "Work", gate=GATE)["task_id"]
        with self.assertRaises(PermissionError):  # no claim cap
            self.r.claim_task(self.guest, t)
        with self.assertRaises(PermissionError):  # verify cap is not claim cap
            self.r.claim_task(self.kevo, t)
        self.r.claim_task(self.codex, t)
        self.r.complete_task(self.codex, t, evidence="tests green")
        with self.assertRaises(PermissionError):  # no verify cap
            self.r.verify_task(self.guest, t)
        self.assertEqual(self.r.verify_task(self.kevo, t)["status"], "Done")
        # Owner bypass remains (User can claim/verify).
        t2 = self.r.create_task(self.owner, "ops", "Owner work", gate=GATE)["task_id"]
        self.assertTrue(self.r.claim_task(self.owner, t2)["ok"])

    def test_unknown_capability_rejected(self):
        with self.assertRaises(ValueError):
            self.r.register_agent("mallory", "agent", ["teleport"])
        with self.assertRaises(ValueError):
            self.r.register_agent("mallory2", "agent", "claim")

    def test_paused_inbox_presence_and_reads_gated(self):
        self.r.post_message(self.owner, "ops", "@codex look")
        self.r.create_task(self.owner, "ops", "Queued", gate=GATE)
        self.r.set_pause(self.owner, "agent", self.codex_id, True)
        inbox = self.r.inbox(self.codex)
        self.assertEqual(inbox, {"attention": [], "mentions": [], "decisions": [], "queued_tasks": [], "notifications": [],
                                 "truncated": {"mentions": False, "decisions": False,
                                               "queued_tasks": False, "notifications": False}})
        presence = self.r.presence(self.codex)
        self.assertEqual([p["name"] for p in presence], ["codex"])  # self only
        self.assertIsNone(presence[0]["current_claim"])
        with self.assertRaises(PermissionError):
            self.r.list_messages(self.codex, "ops")
        with self.assertRaises(PermissionError):
            self.r.list_devices(self.codex)
        with self.assertRaises(PermissionError):  # no task-title leak while paused
            self.r.list_tasks(self.codex, "ops")
        with self.assertRaises(PermissionError):
            self.r.list_tasks(self.codex)
        # Owner still sees everything while paused (emergency-stop control).
        self.assertGreater(len(self.r.presence(self.owner)), 1)
        # Room pause hides queued tasks/decisions from non-owner inbox.
        self.r.set_pause(self.owner, "agent", self.codex_id, False)
        self.r.set_pause(self.owner, "room", "ops", True)
        self.assertEqual(self.r.inbox(self.codex)["queued_tasks"], [])

    def test_backup_restore_drill(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); src = d / "room.db"
            room = Room(str(src))
            o = room.register_agent("owner", "owner"); owner = room.auth(o["token"])
            room.create_room(owner, "ops")
            room.create_task(owner, "ops", "Survive restore", gate=GATE)
            backup = d / "backup.db"
            manifest = backup_database(src, backup)
            self.assertEqual(manifest["integrity"], "ok")
            self.assertEqual(verify_backup(backup)["sha256"], manifest["sha256"])
            with self.assertRaises(ValueError):  # never overwrite
                backup_database(src, backup)
            restored = d / "restored.db"
            result = restore_database(backup, restored)
            self.assertTrue(result["ok"])
            room2 = Room(str(restored))
            owner2 = room2.auth(o["token"])  # token hashes survive; tokens not stored
            tasks = room2.list_tasks(owner2, "ops")
            self.assertEqual([t["title"] for t in tasks], ["Survive restore"])
            with self.assertRaises(ValueError):
                restore_database(backup, restored)
            # Tamper detection.
            data = bytearray(backup.read_bytes()); data[-1] ^= 1
            backup.write_bytes(bytes(data))
            with self.assertRaises(ValueError):
                verify_backup(backup)
            room.db.close(); room2.db.close()  # Windows cannot unlink open DBs

    def test_rate_limiter(self):
        now = [1000.0]
        limiter = RateLimiter({"default": (2, 60)}, clock=lambda: now[0])
        limiter.check("k"); limiter.check("k")
        with self.assertRaises(PermissionError):
            limiter.check("k")
        limiter.check("other")  # separate key unaffected
        now[0] += 61
        limiter.check("k")  # window reset
        # Dispatch integration.
        tight = RateLimiter({"default": (1, 60), "register_agent": (1, 60),
                             "github_event": (1, 60)})
        dispatch(self.r, self.otok, "whoami", {}, limiter=tight, client_key="c1")
        with self.assertRaises(PermissionError):
            dispatch(self.r, self.otok, "whoami", {}, limiter=tight, client_key="c1")

    def test_rate_limit_token_rotation_cannot_bypass(self):
        tight = RateLimiter({"default": (2, 60), "register_agent": (2, 60),
                             "github_event": (2, 60)})
        for i in range(2):
            with self.assertRaises(PermissionError):  # bad token, still counted
                dispatch(self.r, f"fake-{i}", "whoami", {},
                         limiter=tight, client_key="attacker")
        with self.assertRaises(PermissionError) as ctx:
            dispatch(self.r, "fake-3", "whoami", {},
                     limiter=tight, client_key="attacker")
        self.assertIn("rate limit", str(ctx.exception))

    def test_github_webhook_signature(self):
        payload = {"action": "opened",
                   "repository": {"full_name": "mwalikokelvo/KevoRoom"},
                   "pull_request": {"number": 10, "title": "Hardening",
                                    "merged": False,
                                    "html_url": "https://github.com/mwalikokelvo/KevoRoom/pull/10"}}
        raw = json.dumps(payload).encode()
        secret = "test-webhook-secret-not-real"
        sig = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        self.assertTrue(verify_github_signature(secret, raw, sig))
        self.assertFalse(verify_github_signature(secret, raw, "sha256=" + "0" * 64))
        self.assertFalse(verify_github_signature(secret, raw + b" ", sig))
        env = {"KEVOROOM_GITHUB_WEBHOOK_SECRET": secret,
               "KEVOROOM_GITHUB_WEBHOOK_ROOM": "ops",
               "KEVOROOM_GITHUB_WEBHOOK_AGENT_ID": self.codex_id}
        headers = {"X-Hub-Signature-256": sig, "X-GitHub-Event": "pull_request",
                   "X-GitHub-Delivery": "delivery-1"}
        result = handle_github_webhook(self.r, raw, headers, env)
        self.assertFalse(result["duplicate"])
        dup = handle_github_webhook(self.r, raw, headers, env)
        self.assertTrue(dup["duplicate"])  # idempotent replay
        bad = dict(headers, **{"X-Hub-Signature-256": "sha256=" + "0" * 64,
                               "X-GitHub-Delivery": "delivery-2"})
        with self.assertRaises(PermissionError):
            handle_github_webhook(self.r, raw, bad, env)
        with self.assertRaises(PermissionError):  # unconfigured fails closed
            handle_github_webhook(self.r, raw, headers, {})
        bound = dict(env, KEVOROOM_GITHUB_WEBHOOK_REPO="other/repo")
        headers2 = dict(headers, **{"X-GitHub-Delivery": "delivery-3"})
        with self.assertRaises(ValueError):  # repo binding rejects other repos
            handle_github_webhook(self.r, raw, headers2, bound)

    def test_dispatch_e2ee_read_locking(self):
        # Holding the room lock blocks an E2EE read dispatched on another
        # thread until released (no revoke/rotation interleave).
        self.r.create_room(self.owner, "vault", e2ee=True)
        done = threading.Event(); errors = []
        def read():
            try:
                dispatch(self.r, self.otok, "e2ee_status", {"room": "vault"})
            except Exception as e:  # pragma: no cover
                errors.append(e)
            finally:
                done.set()
        with self.r.lock:
            t = threading.Thread(target=read); t.start()
            self.assertFalse(done.wait(0.3))
        t.join(5)
        self.assertTrue(done.is_set()); self.assertEqual(errors, [])

    def test_scheduler_tick_wiring(self):
        calls = []
        original = self.r.automation_tick
        self.r.automation_tick = lambda actor: calls.append(actor["name"]) or {"ok": True}
        try:
            thread, stop = start_scheduler(self.r, 1)
            deadline = time.time() + 5
            while not calls and time.time() < deadline:
                time.sleep(0.05)
            stop.set(); thread.join(5)
        finally:
            self.r.automation_tick = original
        self.assertTrue(calls)
        self.assertEqual(calls[0], "owner")

    def test_stale_actor_owner_checks(self):
        # A forged/stale actor dict claiming owner is re-checked against DB.
        forged = dict(self.guest); forged["role"] = "owner"
        with self.assertRaises(PermissionError):
            self.r.export(forged)
        with self.assertRaises(PermissionError):
            self.r.audit_log(forged)

if __name__ == "__main__":
    unittest.main()
