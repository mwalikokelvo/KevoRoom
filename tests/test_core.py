import unittest
from kevoroom import Room
from kevoroom.server import dispatch

class CoreTest(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        k = self.r.register_agent("kelvin", "owner"); self.kelvin = self.r.auth(k["token"])
        c = self.r.register_agent("codex", "builder"); self.codex = self.r.auth(c["token"]); self.codex_id = c["agent_id"]
        v = self.r.register_agent("kevo", "reviewer"); self.kevo = self.r.auth(v["token"])
        self.room = self.r.create_room(self.kelvin, "ops")
        self.r.add_member(self.kelvin, "ops", self.codex_id)
        self.r.add_member(self.kelvin, "ops", v["agent_id"])

    def test_task_claim_verify_flow(self):
        t = self.r.create_task(self.kelvin, "ops", "Build thing", repo="AnF")
        self.r.claim_task(self.codex, t["task_id"])
        with self.assertRaises(PermissionError):  # duplicate claim prevented
            self.r.claim_task(self.kevo, t["task_id"])
        with self.assertRaises(ValueError):  # evidence required
            self.r.complete_task(self.codex, t["task_id"])
        self.r.complete_task(self.codex, t["task_id"], evidence="PR #1 green")
        with self.assertRaises(PermissionError):  # verifier != builder
            self.r.verify_task(self.codex, t["task_id"])
        self.assertEqual(self.r.verify_task(self.kevo, t["task_id"])["status"], "Done")

    def test_expired_lease_reclaim(self):
        t = self.r.create_task(self.kelvin, "ops", "Stale")
        self.r.claim_task(self.codex, t["task_id"], lease_minutes=-1)
        self.assertTrue(self.r.claim_task(self.kevo, t["task_id"])["ok"])

    def test_decision_immutable_and_approver(self):
        d = self.r.request_decision(self.codex, "ops", "Release?", "Yes")
        with self.assertRaises(PermissionError):
            self.r.decide(self.codex, d["decision_id"], "approved")
        self.r.decide(self.kelvin, d["decision_id"], "approved")
        with self.assertRaises(ValueError):
            self.r.decide(self.kelvin, d["decision_id"], "changed")
        n = self.r.supersede_decision(self.kelvin, d["decision_id"], "Release v2?")
        self.assertTrue(n["decision_id"])

    def test_emergency_stop_and_revoke(self):
        self.r.set_pause(self.kelvin, "agent", self.codex_id, True)
        with self.assertRaises(PermissionError):
            self.r.post_message(self.codex, "ops", "hi")
        self.assertTrue(self.r.heartbeat(self.codex)["ok"])  # heartbeat still allowed
        self.r.set_pause(self.kelvin, "global", None, True)
        with self.assertRaises(PermissionError):
            self.r.post_message(self.kevo, "ops", "hi")
        self.r.set_pause(self.kelvin, "global", None, False)
        self.r.revoke_agent(self.kelvin, self.codex_id)
        with self.assertRaises(PermissionError):
            self.r.auth("anything")

    def test_secret_blocked_and_e2ee_envelope(self):
        with self.assertRaises(ValueError):
            self.r.post_message(self.kevo, "ops", "token ghp_1234567890abcdefghij")
        self.r.create_room(self.kelvin, "private-kelvin", e2ee=True)
        with self.assertRaises(ValueError):
            self.r.post_message(self.kelvin, "private-kelvin", "plain")
        self.assertTrue(self.r.post_message(self.kelvin, "private-kelvin",
                        envelope={"ciphertext": "abc", "alg": "x25519"})["message_id"])

    def test_visibility_and_public_no_authority(self):
        self.r.create_room(self.kelvin, "showcase", visibility="public-read")
        outsider = self.r.auth(self.r.register_agent("guest")["token"])
        self.assertEqual(self.r.list_messages(outsider, "showcase"), [])
        with self.assertRaises(PermissionError):
            self.r.post_message(outsider, "showcase", "hi")

    def test_inbox_export_audit_presence(self):
        self.r.post_message(self.kelvin, "ops", "@codex please look")
        self.r.create_task(self.kelvin, "ops", "Queued one")
        inbox = self.r.inbox(self.codex)
        self.assertEqual(len(inbox["mentions"]), 1); self.assertEqual(len(inbox["queued_tasks"]), 1)
        exp = self.r.export(self.kelvin)
        self.assertIn("tasks", exp); self.assertNotIn("token_hash", str(exp["agents"]))
        self.assertTrue(self.r.audit_log(self.kelvin))
        self.assertTrue(any(p["online"] for p in self.r.presence()))
        self.assertTrue(self.r.allowance())

    def test_extension_validators(self):
        self.assertTrue(Room.validate_marketplace_manifest(
            {"name": "skill", "version": "1", "scopes": ["read"], "signature": "sig"})["ok"])
        with self.assertRaises(ValueError):
            Room.validate_marketplace_manifest({"name": "x"})
        self.assertTrue(Room.validate_automation_recipe(
            {"name": "r", "trigger": "pr_merged", "action": "create_verify_task"})["ok"])
        with self.assertRaises(ValueError):  # cannot bypass decision gates
            Room.validate_automation_recipe({"name": "r", "trigger": "x", "action": "merge"})

    def test_dispatch_and_mcp_tools(self):
        tok = self.r.register_agent("dot", "queue")["token"]
        # registration via dispatch is closed once owner exists
        with self.assertRaises(PermissionError):
            dispatch(self.r, None, "register_agent", {"name": "mallory"})
        self.assertEqual(dispatch(self.r, tok, "whoami", {})["name"], "dot")

if __name__ == "__main__":
    unittest.main()
