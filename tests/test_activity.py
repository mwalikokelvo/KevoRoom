import unittest
from kevoroom.activity import parse_ask
from kevoroom.core import Room
from kevoroom.server import dispatch
from kevoroom.prompting import GATE_TEMPLATE as GATE

class ActivityViewsTest(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        self.owner_reg = self.room.register_agent("owner", "owner")
        self.owner = self.room.auth(self.owner_reg["token"])
        self.bot = self.room.register_agent("codex", "builder", ["read", "post", "claim"])
        self.codex = self.room.auth(self.bot["token"])
        self.room.create_room(self.owner, "ops")
        self.room.add_member(self.owner, "ops", self.bot["agent_id"])
        self.waiting = self.room.create_task(self.codex, "ops", "Waiting task", "AnF", gate=GATE)["task_id"]
        self.working = self.room.create_task(self.codex, "ops", "Working task", "KevoRoom", gate=GATE)["task_id"]
        self.room.claim_task(self.codex, self.working)
        self.blocked = self.room.create_task(self.codex, "ops", "Blocked task", "AnF", gate=GATE)["task_id"]
        self.room.db.execute("UPDATE tasks SET status='Blocked' WHERE id=?", (self.blocked,))
        self.room.db.commit()
        self.room.request_decision(self.codex, "ops", "Ship it?", "Yes")

    def test_ask_activity_states_repos_and_timers(self):
        out = dispatch(self.room, self.owner_reg["token"], "ask",
                       {"query": "activity:waiting repo:AnF"})
        self.assertEqual([i["title"] for i in out["items"]], ["Waiting task"])
        self.assertEqual(out["items"][0]["state"], "waiting")
        self.assertIn("age_seconds", out["items"][0])
        self.assertEqual(out["repo_lanes"][0]["repo"], "AnF")
        working = self.room.ask(self.owner, "activity:working agent:codex")
        self.assertTrue(any(i["title"] == "Working task" for i in working["items"]))
        self.assertTrue(any(i["kind"] == "agent" and i["title"] == "codex"
                            and i["state"] == "working" for i in working["items"]))
        self.assertGreaterEqual(working["counts"]["blocked"], 1)
        with self.assertRaises(ValueError):
            parse_ask("activity:sleeping")
        with self.assertRaises(PermissionError):
            dispatch(self.room, self.bot["token"], "ask", {"query": ""})

    def test_saved_views_server_side_owner_only(self):
        saved = dispatch(self.room, self.owner_reg["token"], "save_view",
                         {"name": "Waiting AnF", "query": "activity:waiting repo:AnF"})
        views = dispatch(self.room, self.owner_reg["token"], "list_views", {})
        self.assertEqual([(v["name"], v["query"]) for v in views],
                         [("Waiting AnF", "activity:waiting repo:AnF")])
        again = self.room.save_view(self.owner, "Waiting AnF", "activity:blocked")
        self.assertEqual(again["id"], saved["id"])  # update, not duplicate
        self.assertEqual(len(self.room.list_views(self.owner)), 1)
        with self.assertRaises(PermissionError):
            dispatch(self.room, self.bot["token"], "save_view",
                     {"name": "x", "query": "activity:waiting"})
        self.assertTrue(self.room.delete_view(self.owner, saved["id"])["ok"])
        self.assertEqual(self.room.list_views(self.owner), [])

    def test_dashboard_carries_live_activity_and_views(self):
        self.room.save_view(self.owner, "Waiting", "activity:waiting")
        d = self.room.dashboard(self.owner)
        states = {i["title"]: i["state"] for i in d["activity"]}
        self.assertEqual(states["Waiting task"], "waiting")
        self.assertEqual(states["Working task"], "working")
        self.assertEqual(states["Blocked task"], "blocked")
        self.assertEqual(d["views"][0]["name"], "Waiting")
        self.assertGreaterEqual(d["counts"]["activity_waiting"], 2)

    def test_review_fixes_null_query_quoted_room_and_export(self):
        saved = self.room.save_view(self.owner, "empty", None)
        self.assertEqual(saved["query"], "")
        self.room.db.execute("UPDATE saved_views SET query=NULL WHERE id=?", (saved["id"],))
        self.room.db.commit()
        self.assertEqual(self.room.list_views(self.owner)[0]["query"], "")
        self.assertEqual(parse_ask('room:"my room" activity:waiting')["room"], "my room")
        self.assertEqual(parse_ask('room:"my room" activity:waiting')["text"], "")
        exported = self.room.export(self.owner)
        self.assertIn("saved_views", exported)
        self.assertEqual(len(exported["saved_views"]), 1)

if __name__ == "__main__":
    unittest.main()
