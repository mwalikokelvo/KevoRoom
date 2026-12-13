import copy, json, unittest
from pathlib import Path

from kevoroom.core import Room
from kevoroom.prompting import validate_gate
from kevoroom.registry import _norm
from kevoroom.seed import seed_registry

SEED = Path(__file__).parent.parent / "seed" / "registry.json"


def load():
    return json.loads(SEED.read_text())


class SeedTest(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        owner = self.room.register_agent("kelvin", "owner")
        self.kelvin = self.room.auth(owner["token"])

    def test_seed_file_every_queued_built_has_real_gate(self):
        data = load()
        names = [_norm(e["capability"]) for e in data["capabilities"]]
        self.assertEqual(len(names), len(set(names)), "duplicate in seed")
        rules = [_norm(r["rule"]) for r in data["rules"]]
        self.assertEqual(len(rules), len(set(rules)), "duplicate rule")
        for e in data["capabilities"]:
            if e["status"] in ("queued", "built"):
                gate = validate_gate(e.get("gate"), e["capability"])
                self.assertEqual(set(gate) - {"unclear"},
                                 {"outcome", "check", "research",
                                  "interview", "examples"})

    def test_seed_twice_is_idempotent(self):
        data = load()
        first = seed_registry(self.room, self.kelvin, data)
        second = seed_registry(self.room, self.kelvin, load())
        self.assertEqual(first, second)
        self.assertEqual(first["total"], len(data["capabilities"]))
        self.assertEqual(first["rules_total"], len(data["rules"]))
        self.assertEqual(first["duplicates"], [])
        rows = self.room.registry_list(self.kelvin)["capabilities"]
        for row in rows:
            if row["status"] in ("queued", "built"):
                self.assertIsNotNone(row["prompt_gate"], row["capability"])

    def test_ungated_or_duplicate_seed_writes_nothing(self):
        data = load()
        ungated = copy.deepcopy(data)
        for e in ungated["capabilities"]:
            if e["status"] == "queued":
                del e["gate"]
                break
        with self.assertRaises(ValueError):
            seed_registry(self.room, self.kelvin, ungated)
        dup = copy.deepcopy(data)
        dup["capabilities"].append(dict(dup["capabilities"][0]))
        with self.assertRaises(ValueError):
            seed_registry(self.room, self.kelvin, dup)
        self.assertEqual(self.room.registry_list(self.kelvin)["total"], 0)
        self.assertEqual(len(self.room.list_rules(self.kelvin)["rules"]), 0)

    def test_cli_reads_utf8_seed_and_token_file(self):
        import io, tempfile
        from contextlib import redirect_stdout
        from kevoroom.seed import main
        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / "room.db")
            room = Room(db)
            owner = room.register_agent("kelvin", "owner")
            room.db.close()  # Windows: open sqlite blocks temp cleanup
            token_file = Path(tmp) / "owner-token.txt"
            token_file.write_text(owner["token"] + "\n", encoding="utf-8")
            out = io.StringIO()
            with redirect_stdout(out):
                rc = main([str(SEED), "--db", db,
                           "--token-file", str(token_file)])
            self.assertEqual(rc, 0)
            self.assertNotIn(owner["token"], out.getvalue())
            summary = json.loads(out.getvalue())
            self.assertEqual(summary["total"], len(load()["capabilities"]))
            self.assertEqual(summary["duplicates"], [])

    def test_reseed_preserves_recorded_failure(self):
        data = load()
        seed_registry(self.room, self.kelvin, data)
        first = data["capabilities"][0]
        self.room.registry_update(
            self.kelvin, first["capability"], status="failed",
            evidence="device test failed Dec 13; keep this evidence")
        summary = seed_registry(self.room, self.kelvin, load())
        self.assertEqual([p["capability"] for p in summary["preserved"]],
                         [first["capability"]])
        row = [r for r in self.room.registry_list(self.kelvin)["capabilities"]
               if r["capability"] == first["capability"]][0]
        self.assertEqual(row["status"], "failed")
        self.assertIn("keep this evidence", row["evidence"])
        self.assertIsNotNone(row["prompt_gate"])
        # Explicit overwrite restores the seed snapshot.
        seed_registry(self.room, self.kelvin, load(), overwrite=True)
        row = [r for r in self.room.registry_list(self.kelvin)["capabilities"]
               if r["capability"] == first["capability"]][0]
        self.assertEqual(row["status"], first["status"])

    def test_seed_is_owner_only(self):
        bot = self.room.register_agent("codex", "builder", ["read"])
        with self.assertRaises(PermissionError):
            seed_registry(self.room, self.room.auth(bot["token"]), load())


if __name__ == "__main__":
    unittest.main()
