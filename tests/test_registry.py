import time, unittest
from kevoroom.core import Room
from kevoroom.server import TOOLS, dispatch
from kevoroom.prompting import GATE_TEMPLATE as GATE

class RegistryTest(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        self.owner = self.room.register_agent("kelvin", "owner")
        self.kelvin = self.room.auth(self.owner["token"])
        self.bot = self.room.register_agent("codex", "builder", ["read", "post"])
        self.codex = self.room.auth(self.bot["token"])

    def test_add_list_filter_and_upsert(self):
        e = self.room.registry_add(
            self.kelvin, "Planets interface", source="Ryu study",
            status="built", evidence="PR #13 merged, CI green; real-device UNVERIFIED",
            allocation=["KevoRoom"], reuse_candidates=["AnF orbit home"],
            next_action="Kelvin real-device look", owner="kevo", gate=GATE)
        self.assertEqual(e["allocation"], ["KevoRoom"])
        again = self.room.registry_add(self.kelvin, "Planets interface",
                                       status="built", evidence="PR #13",
                                       allocation=["KevoRoom", "shared"], gate=GATE)
        self.assertEqual(again["id"], e["id"])
        out = self.room.registry_list(self.codex, app="KevoRoom")
        self.assertEqual(out["total"], 1)
        self.assertEqual(out["counts"], {"built": 1})
        self.assertEqual(self.room.registry_list(self.kelvin, query="ryu")["total"], 1)

    def test_evidence_required_and_allocation_validated(self):
        for status in ("proven", "failed", "rejected"):
            with self.assertRaises(ValueError):
                self.room.registry_add(self.kelvin, f"x-{status}", status=status)
        with self.assertRaises(ValueError):
            self.room.registry_add(self.kelvin, "bad app", allocation=["Nope"])
        with self.assertRaises(ValueError):
            self.room.registry_add(self.kelvin, "bad status", status="done")

    def test_owner_only_writes_and_secret_scan(self):
        with self.assertRaises(PermissionError):
            self.room.registry_add(self.codex, "sneaky")
        with self.assertRaises(ValueError):
            self.room.registry_add(self.kelvin, "leak",
                                   evidence="api_key=supersecretvalue123")

    def test_update_status(self):
        self.room.registry_add(self.kelvin, "Voice huddle", status="queued",
                               allocation=["KevoRoom"], next_action="real-device gate", gate=GATE)
        out = self.room.registry_update(
            self.kelvin, "Voice huddle", status="failed",
            evidence="UNVERIFIED on real device; provider not chosen")
        self.assertEqual(out["status"], "failed")
        with self.assertRaises(ValueError):
            self.room.registry_update(self.kelvin, "missing", status="built", gate=GATE)

    def test_harvest_check_registers_and_flags_duplicates(self):
        self.room.registry_add(self.kelvin, "Saved views", status="built",
                               evidence="PR #11", allocation=["KevoRoom"], gate=GATE)
        out = self.room.harvest_check(self.kelvin, "delphitools study", [
            "saved views", {"capability": "QR pairing",
                            "allocation": ["shared", "AnF", "KevoRoom"]}])
        self.assertEqual(out["results"][0]["action"], "already-registered")
        self.assertEqual(out["results"][1]["action"], "registered-learned")
        self.assertIn("AnFBooks", out["results"][1]["check_apps"])
        self.assertEqual(self.room.registry_list(self.kelvin)["total"], 2)

    def test_audit_stranded_stale_failures(self):
        old = int(time.time()) - 10 * 86400
        self.room.registry_add(self.kelvin, "Old idea", status="learned")
        self.room.registry_add(self.kelvin, "Old queue", status="queued",
                               next_action="build it", gate=GATE)
        self.room.registry_add(self.kelvin, "Extensa on Kelvin laptop",
                               status="rejected",
                               evidence="needs NVIDIA dGPU + 32GB RAM; laptop 8.3GB integrated")
        self.room.db.execute("UPDATE capabilities SET updated=?", (old,))
        self.room.db.commit()
        audit = self.room.registry_audit(self.kelvin, stale_days=7)
        self.assertEqual(audit["stranded_learned"], ["Old idea"])
        self.assertEqual(audit["stale_queued"], ["Old queue"])
        self.assertIn("Old idea", audit["missing_next_action"])
        self.assertEqual(audit["rejected"], ["Extensa on Kelvin laptop"])
        self.assertEqual(audit["total"], 3)

    def test_corrections_as_rules_and_dispatch(self):
        self.room.add_rule(self.kelvin, "Smart allocation at all times",
                           source="Kelvin Dec 12 2026")
        self.room.add_rule(self.kelvin, "Smart allocation at all times")
        rules = dispatch(self.room, self.owner["token"], "list_rules", {})
        self.assertEqual(len(rules["rules"]), 1)
        for tool in ("registry_add", "registry_list", "registry_update",
                     "harvest_check", "registry_audit", "add_rule", "list_rules"):
            self.assertIn(tool, TOOLS)
        out = dispatch(self.room, self.owner["token"], "registry_audit", {})
        self.assertEqual(out["total"], 0)

    def test_review_regressions(self):
        # String inputs must not silently corrupt data.
        with self.assertRaises(ValueError):
            self.room.harvest_check(self.kelvin, "s", "QR pairing")
        with self.assertRaises(ValueError):
            self.room.registry_add(self.kelvin, "x", reuse_candidates="AnF orbit")
        with self.assertRaises(ValueError):
            self.room.registry_add(self.kelvin, "x", allocation="AnF")
        with self.assertRaises(ValueError):
            self.room.harvest_check(self.kelvin, "s", [123])
        with self.assertRaises(ValueError):
            self.room.harvest_check(self.kelvin, "s", [{"capability": ""}])
        self.assertEqual(self.room.registry_list(self.kelvin)["total"], 0)
        # Normalized upsert: case variants are one row; update finds it.
        self.room.registry_add(self.kelvin, "Saved views", status="proven",
                               evidence="PR #11 laptop health OK",
                               allocation=["KevoRoom", "KevoRoom"])
        again = self.room.registry_add(self.kelvin, "saved views",
                                       status="proven", allocation=["shared"])
        self.assertEqual(again["allocation"], ["shared"])
        self.assertEqual(again["evidence"], "PR #11 laptop health OK")
        self.assertEqual(self.room.registry_list(self.kelvin)["total"], 1)
        out = self.room.registry_update(self.kelvin, "SAVED VIEWS",
                                        next_action="reuse verdict")
        self.assertEqual(out["next_action"], "reuse verdict")
        # Harvest batch pre-validation: invalid later candidate writes nothing.
        with self.assertRaises(ValueError):
            self.room.harvest_check(self.kelvin, "s",
                                    ["Good one", {"capability": "Bad",
                                                  "allocation": ["Nope"]}])
        self.assertEqual(self.room.registry_list(self.kelvin)["total"], 1)
        # Harvest label reflects real status; rule source preserved.
        out = self.room.harvest_check(self.kelvin, "s", [
            {"capability": "Extensa here", "status": "rejected",
             "evidence": "needs dGPU"}])
        self.assertEqual(out["results"][0]["action"], "registered-rejected")
        self.room.add_rule(self.kelvin, "Smart allocation", source="Kelvin")
        self.room.add_rule(self.kelvin, "smart allocation")
        self.assertEqual(self.room.list_rules(self.kelvin)["rules"][0]["source"],
                         "Kelvin")
        with self.assertRaises(ValueError):
            self.room.registry_audit(self.kelvin, stale_days=-1)
        with self.assertRaises(ValueError):
            self.room.registry_list(self.kelvin, status="done")
        # Non-owner writes blocked on every path.
        for fn in (lambda: self.room.registry_update(self.codex, "Saved views"),
                   lambda: self.room.harvest_check(self.codex, "s", ["y"]),
                   lambda: self.room.add_rule(self.codex, "r")):
            with self.assertRaises(PermissionError):
                fn()
        # Harvest pre-validation complete: secret/type errors write nothing.
        before = self.room.registry_list(self.kelvin)["total"]
        for bad in ({"capability": "Bad", "reuse_candidates": ["api_key=supersecretvalue123"]},
                    {"capability": "Bad", "evidence": ["x"]},
                    {"capability": "Bad", "owner": ["x"]}):
            with self.assertRaises(ValueError):
                self.room.harvest_check(self.kelvin, "s", ["Good one", bad])
        self.assertEqual(self.room.registry_list(self.kelvin)["total"], before)
        with self.assertRaises(ValueError):
            self.room.harvest_check(self.kelvin, "s", [])
        with self.assertRaises(ValueError):
            self.room.registry_add(self.kelvin, ["x"])
        with self.assertRaises(ValueError):
            self.room.registry_add(self.kelvin, "x2", owner=["x"])
        with self.assertRaises(ValueError):
            self.room.registry_update(self.kelvin, None)
        # Empty-normalized names rejected, never collide into one row.
        for fn in (lambda: self.room.registry_add(self.kelvin, "!!!"),
                   lambda: self.room.registry_add(self.kelvin, "???"),
                   lambda: self.room.add_rule(self.kelvin, "!!!"),
                   lambda: self.room.add_rule(self.kelvin, "???")):
            with self.assertRaises(ValueError):
                fn()

    def test_export_includes_registry(self):
        self.room.registry_add(self.kelvin, "Gate merge queue", status="built",
                               evidence="PR #15", allocation=["KevoRoom"], gate=GATE)
        self.room.add_rule(self.kelvin, "Never force merge")
        out = self.room.export(self.kelvin)
        self.assertEqual(len(out["capabilities"]), 1)
        self.assertEqual(len(out["correction_rules"]), 1)

if __name__ == "__main__":
    unittest.main()
