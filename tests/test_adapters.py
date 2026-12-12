import time, unittest
from kevoroom import Room
from kevoroom.adapters import PARTNERS, adapter_template, all_templates, negotiate
from kevoroom.server import dispatch

class AdapterContractTest(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        k = self.r.register_agent("kelvin", "owner")
        self.kelvin = self.r.auth(k["token"]); self.owner_token = k["token"]
        self.room = self.r.create_room(self.kelvin, "ops")
        self.agents = {}
        for partner in PARTNERS:
            t = adapter_template(partner)
            reg = self.r.register_agent(partner, t["role"], t["capabilities"])
            self.r.add_member(self.kelvin, "ops", reg["agent_id"])
            self.agents[partner] = (self.r.auth(reg["token"]), reg["token"])

    def test_templates_complete_for_every_partner(self):
        self.assertEqual({t["partner"] for t in all_templates()}, {"kevo","dot","codex","grok","claude"})
        for t in all_templates():
            for field in ("role","door","lane","schedule_minutes","capabilities",
                          "room_api_versions","token_env","join_steps","checkin_contract","prompt_template"):
                self.assertTrue(t[field], f"{t['partner']} missing {field}")
            self.assertIn("UNVERIFIED", t["checkin_contract"])
            self.assertNotIn("ghp_", t["prompt_template"])  # env-var name only, no secret

    def test_negotiation_compatible_degraded_incompatible(self):
        ok = negotiate(["1"], ["read","post"]); self.assertEqual(ok["status"], "active")
        deg = negotiate(["1.2"], ["read","teleport"])
        self.assertEqual(deg["status"], "degraded"); self.assertEqual(deg["degraded_capabilities"], ["teleport"])
        bad = negotiate(["2"], ["read"]); self.assertFalse(bad["compatible"])

    def test_every_partner_registers_and_checks_in(self):
        for partner, (agent, _tok) in self.agents.items():
            t = adapter_template(partner)
            reg = self.r.register_adapter(agent, partner, t["adapter_version"],
                                          t["room_api_versions"], t["capabilities"], t["schedule_minutes"])
            self.assertEqual(reg["status"], "active", partner)
            ci = self.r.checkin(agent)
            self.assertTrue(ci["ok"] and not ci["paused"], partner)
            self.assertEqual(ci["next_checkin_minutes"], t["schedule_minutes"])
            self.assertIn("queued_tasks", ci["inbox"])

    def test_checkin_paused_heartbeat_only(self):
        agent, _ = self.agents["grok"]
        self.r.set_pause(self.kelvin, "agent", agent["id"], True)
        ci = self.r.checkin(agent)
        self.assertTrue(ci["paused"]); self.assertEqual(ci["inbox"]["queued_tasks"], [])

    def test_stale_agent_detection(self):
        agent, _ = self.agents["codex"]
        self.r.register_adapter(agent, "codex", schedule_minutes=60,
                                room_api_versions=["1"], capabilities=["read"])
        self.r.checkin(agent)
        self.assertNotIn("codex", [s["name"] for s in self.r.stale_agents()])
        old = int(time.time()) - 3 * 3600  # > 2x schedule
        self.r.db.execute("UPDATE agents SET last_heartbeat=? WHERE id=?", (old, agent["id"]))
        self.r.db.execute("UPDATE adapters SET last_checkin=? WHERE agent_id=?", (old, agent["id"]))
        self.r.db.commit()
        self.assertIn("codex", [s["name"] for s in self.r.stale_agents()])

    def test_digest_from_room_state_and_permission(self):
        codex, _ = self.agents["codex"]; grok, _ = self.agents["grok"]
        t = self.r.create_task(self.kelvin, "ops", "Ship adapters")
        self.r.claim_task(codex, t["task_id"])
        self.r.complete_task(codex, t["task_id"], evidence="tests green")
        self.r.request_decision(codex, "ops", "Release?", "Not yet")
        d = self.r.digest(grok)  # Bot 8 lane: digest capability
        self.assertEqual(len(d["needs_kelvin"]), 1)
        self.assertEqual(len(d["in_flight"]), 1)
        self.assertIn("Needs Kelvin: 1", d["summary"])
        with self.assertRaises(PermissionError):  # builder has no digest capability
            self.r.digest(codex)

    def test_dispatch_adapter_surface(self):
        _agent, tok = self.agents["dot"]
        templates = dispatch(self.r, tok, "adapter_templates", {})
        self.assertEqual(len(templates), 5)
        reg = dispatch(self.r, tok, "register_adapter",
                       {"partner": "dot", "room_api_versions": ["1"],
                        "capabilities": ["read","queue","digest"], "schedule_minutes": 60})
        self.assertEqual(reg["status"], "active")
        self.assertTrue(dispatch(self.r, tok, "checkin", {})["ok"])
        self.assertIn("summary", dispatch(self.r, tok, "digest", {}))

if __name__ == "__main__":
    unittest.main()
