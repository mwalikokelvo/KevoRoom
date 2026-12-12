import unittest
from kevoroom import Room
from kevoroom.server import dispatch

class CoreTest(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        k = self.r.register_agent("kelvin", "owner"); self.kelvin = self.r.auth(k["token"]); self.owner_token = k["token"]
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
        self.r.claim_task(self.codex, t["task_id"])
        self.r.db.execute("UPDATE tasks SET lease_expires=0 WHERE id=?", (t["task_id"],)); self.r.db.commit()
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
            {"name": "skill", "version": "1", "scopes": ["read"], "signature": "sig-0123456789abcdef"})["ok"])
        with self.assertRaises(ValueError):
            Room.validate_marketplace_manifest({"name": "x"})
        self.assertTrue(Room.validate_automation_recipe(
            {"name": "r", "trigger": "pr_merged", "action": "create_verify_task"})["ok"])
        with self.assertRaises(ValueError):  # cannot bypass decision gates
            Room.validate_automation_recipe({"name": "r", "trigger": "x", "action": "merge"})

    def test_dispatch_and_mcp_tools(self):
        with self.assertRaises(PermissionError):  # unauthenticated cannot register
            dispatch(self.r, None, "register_agent", {"name": "mallory"})
        # owner invites a new agent via dispatch
        invited = dispatch(self.r, self._owner_token(), "register_agent", {"name": "dot", "role": "queue"})
        self.assertEqual(dispatch(self.r, invited["token"], "whoami", {})["name"], "dot")

    def _owner_token(self):
        return self.owner_token

    def test_review_bypasses_closed(self):
        guest = self.r.auth(self.r.register_agent("guest2")["token"])
        t = self.r.create_task(self.kelvin, "ops", "Gate")
        with self.assertRaises(Exception):  # non-member cannot verify unclaimed task
            self.r.verify_task(guest, t["task_id"])
        with self.assertRaises(ValueError):  # cannot create already-Done
            self.r.create_task(self.kelvin, "ops", "Fake", status="Done")
        self.r.claim_task(self.codex, t["task_id"])
        with self.assertRaises(ValueError):  # not in review yet
            self.r.verify_task(self.kevo, t["task_id"])
        # self-approver impossible: approver forced to owner
        d = self.r.request_decision(self.codex, "ops", "Merge?", approver_id=self.codex_id)
        self.assertEqual(d["approver_id"], self.kelvin["id"])
        # emergency stop gates complete/verify/decide
        self.r.set_pause(self.kelvin, "global", None, True)
        with self.assertRaises(PermissionError):
            self.r.complete_task(self.codex, t["task_id"], evidence="x")
        with self.assertRaises(PermissionError):
            self.r.decide(self.kelvin, d["decision_id"], "approved")
        self.r.set_pause(self.kelvin, "global", None, False)
        self.r.complete_task(self.codex, t["task_id"], evidence="PR green")
        self.r.verify_task(self.kevo, t["task_id"])
        with self.assertRaises(PermissionError):  # terminal task cannot be reclaimed
            self.r.claim_task(self.codex, t["task_id"])
        # validators allowlist
        with self.assertRaises(ValueError):
            Room.validate_automation_recipe({"name": "r", "trigger": "x", "action": "merge_pr"})
        with self.assertRaises(ValueError):
            Room.validate_marketplace_manifest({"name": "s", "version": "1", "scopes": ["merge"],
                                                "signature": "sig-0123456789abcdef"})
        with self.assertRaises(ValueError):  # Done cannot be resurrected
            self.r.release_claim(self.codex, t["task_id"])
        with self.assertRaises(ValueError):  # envelope rejected outside E2EE
            self.r.post_message(self.kevo, "ops", "hi", envelope={"x": "ghp_1234567890abcdefghij"})
        with self.assertRaises(ValueError):  # secret in decision options blocked
            self.r.request_decision(self.codex, "ops", "Q?", options=["ghp_1234567890abcdefghij"])
        # inbox does not leak private-room mentions to non-members
        self.r.post_message(self.kelvin, "ops", "@guest2 secret plan")
        self.assertEqual(self.r.inbox(guest)["mentions"], [])

if __name__ == "__main__":
    unittest.main()
