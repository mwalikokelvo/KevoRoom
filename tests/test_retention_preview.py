import unittest

from kevoroom.core import Room
from kevoroom.retention_preview import DAY, preview
from kevoroom.server import TOOLS, dispatch

NOW = 1_800_000_000


class RetentionPreviewTest(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        owner = self.room.register_agent("owner", "owner", kind="human")
        self.owner = self.room.auth(owner["token"])
        self.owner_token = owner["token"]
        partner = self.room.register_agent("partner")
        self.partner = self.room.auth(partner["token"])
        room = self.room.create_room(self.owner, "general")
        self.room_id = room["room_id"]
        old = NOW - 100 * DAY
        db = self.room.db
        db.execute("INSERT INTO messages(id,room_id,agent_id,kind,body,"
                   "created) VALUES('m-old',?,?,'note','secret body',?)",
                   (self.room_id, self.owner["id"], old))
        db.execute("INSERT INTO messages(id,room_id,agent_id,kind,body,"
                   "created) VALUES('m-new',?,?,'note','fresh',?)",
                   (self.room_id, self.owner["id"], NOW - DAY))
        for tid, status, updated in (("t-done", "Done", old),
                                     ("t-open", "In flight", old),
                                     ("t-fresh", "Done", NOW - DAY)):
            db.execute("INSERT INTO tasks(id,room_id,title,status,created,"
                       "updated) VALUES(?,?,?, ?,?,?)",
                       (tid, self.room_id, "title " + tid, status,
                        old, updated))
        db.execute("INSERT INTO decisions(id,room_id,question,created,"
                   "decided) VALUES('d-done',?,'q?',?,?)",
                   (self.room_id, old, old))
        db.execute("INSERT INTO decisions(id,room_id,question,created)"
                   " VALUES('d-open',?,'q2?',?)", (self.room_id, old))
        db.execute("INSERT INTO audit(agent_id,action,created)"
                   " VALUES(?,'old',?)", (self.owner["id"], old))
        db.commit()

    def counts(self):
        return {t: self.room.db.execute(
            f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in ("messages", "tasks", "decisions", "audit")}

    def test_preview_counts_protected_and_deletes_nothing(self):
        before = self.counts()
        out = preview(self.room, self.owner, keep_days=90, now=NOW)
        self.assertTrue(out["dry_run"] and out["deletes_nothing"])
        self.assertEqual(out["domains"]["messages"]["eligible"], 1)
        self.assertEqual(out["domains"]["messages"]["protected"], 1)
        self.assertEqual(out["domains"]["tasks"]["eligible"], 1)
        self.assertEqual(out["domains"]["tasks"]["protected"], 1)
        self.assertEqual(out["domains"]["decisions"]["eligible"], 1)
        self.assertEqual(out["domains"]["decisions"]["protected"], 1)
        self.assertGreaterEqual(out["domains"]["audit"]["eligible"], 1)
        self.assertEqual(self.counts(), before)

    def test_receipt_carries_no_content(self):
        out = preview(self.room, self.owner, keep_days=90, now=NOW)
        blob = repr(out)
        self.assertNotIn("secret body", blob)
        self.assertNotIn("title t-done", blob)
        self.assertNotIn("q?", blob)

    def test_notice_floor_and_overdue_states(self):
        out = preview(self.room, self.owner, keep_days=90, now=NOW)
        sample = out["domains"]["messages"]["sample"][0]
        self.assertEqual(sample["state"], "overdue")
        future = NOW + 3 * DAY
        out = preview(self.room, self.owner, keep_days=90, notice_days=7,
                      starts_at=future, now=NOW)
        sample = out["domains"]["messages"]["sample"][0]
        self.assertEqual(sample["leaves_at"], future)
        self.assertEqual(sample["state"], "in_notice_window")

    def test_batch_bound_says_so(self):
        out = preview(self.room, self.owner, keep_days=1, batch=1, now=NOW)
        messages = out["domains"]["messages"]
        self.assertEqual(len(messages["sample"]), 1)
        self.assertTrue(messages["sample_truncated"])
        self.assertEqual(messages["stop_reason"], "batch_budget")

    def test_owner_only_and_dispatch(self):
        with self.assertRaises(PermissionError):
            preview(self.room, self.partner, now=NOW)
        self.assertIn("retention_preview", TOOLS)
        out = dispatch(self.room, self.owner_token, "retention_preview",
                       {"keep_days": 90})
        self.assertTrue(out["deletes_nothing"])

    def test_bad_policy_rejected(self):
        for kwargs in ({"keep_days": 0}, {"keep_days": "90"},
                       {"notice_days": -1}, {"batch": 0},
                       {"starts_at": "soon"}):
            with self.assertRaises(ValueError):
                preview(self.room, self.owner, now=NOW, **kwargs)


if __name__ == "__main__":
    unittest.main()
