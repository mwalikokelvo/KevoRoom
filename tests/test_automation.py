import time, unittest
from kevoroom.core import Room
from kevoroom.server import STATIC, dispatch
from kevoroom.prompting import GATE_TEMPLATE as GATE

class AutomationTest(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        self.owner = self.room.register_agent("kelvin", "owner")
        self.kelvin = self.room.auth(self.owner["token"])
        self.bot = self.room.register_agent("codex", "builder", ["read", "post", "claim"])
        self.codex = self.room.auth(self.bot["token"])
        self.room.create_room(self.kelvin, "ops")
        self.room.add_member(self.kelvin, "ops", self.bot["agent_id"])

    def recipe(self, **kw):
        base = {"name": "verify merged", "room": "ops", "trigger": "pr_merged",
                "action": "queue_task", "action_config": {"title": "Verify {task}"},
                "enabled": True}
        base.update(kw); return base

    def merged_pr(self, number=7, title="thing"):
        return self.room.github_event(self.codex, "ops", "pull_request", {
            "action": "closed",
            "repository": {"full_name": "mwalikokelvo/KevoRoom"},
            "pull_request": {"number": number, "title": title, "merged": True,
                             "html_url": f"https://github.com/mwalikokelvo/KevoRoom/pull/{number}"}},
            f"delivery-{number}")

    def test_forbidden_actions_and_owner_only(self):
        for action in ("approve", "merge", "release", "spend", "decide", "verify_task"):
            with self.assertRaises(ValueError):
                self.room.automation_create(self.kelvin, self.recipe(action=action))
        with self.assertRaises(PermissionError):
            self.room.automation_create(self.codex, self.recipe())
        with self.assertRaises(PermissionError):
            self.room.automation_list(self.codex)
        with self.assertRaises(PermissionError):
            self.room.automation_tick(self.codex)
        with self.assertRaises(ValueError):  # unknown placeholder
            self.room.automation_create(self.kelvin, self.recipe(
                action_config={"title": "Hi {evil}"}))
        with self.assertRaises(ValueError):  # secret-like title blocked
            self.room.automation_create(self.kelvin, self.recipe(
                action_config={"title": "token: abcdefgh12345678"}))

    def test_pr_merged_queues_verify_task_once_idempotent(self):
        self.merged_pr()
        made = dispatch(self.room, self.owner["token"], "automation_create",
                        {"recipe": self.recipe()})
        self.assertTrue(made["enabled"])
        out = self.room.automation_tick(self.kelvin)
        self.assertEqual(out["results"][0]["runs"][0]["status"], "done")
        titles = [t["title"] for t in self.room.list_tasks(self.kelvin, "ops")]
        self.assertIn("Verify PR #7: thing", titles)
        out2 = self.room.automation_tick(self.kelvin)
        self.assertEqual(out2["results"][0]["runs"], [])  # done events filtered out
        titles2 = [t["title"] for t in self.room.list_tasks(self.kelvin, "ops")]
        self.assertEqual(titles2.count("Verify PR #7: thing"), 1)
        actions = [a["action"] for a in self.room.audit_log(self.kelvin)]
        self.assertIn("automation_run", actions)

    def test_dry_run_writes_no_task_or_message(self):
        self.merged_pr()
        made = self.room.automation_create(self.kelvin, self.recipe(enabled=False))
        before = len(self.room.list_tasks(self.kelvin, "ops"))
        out = self.room.automation_dry_run(self.kelvin, made["id"])
        self.assertEqual(out["runs"][0]["status"], "dry_run")
        self.assertEqual(len(self.room.list_tasks(self.kelvin, "ops")), before)
        # Disabled recipe does not fire on tick; dry-run did not consume event.
        self.assertEqual(self.room.automation_tick(self.kelvin)["results"], [])
        self.room.automation_set_enabled(self.kelvin, made["id"], True)
        out = self.room.automation_tick(self.kelvin)
        self.assertEqual(out["results"][0]["runs"][0]["status"], "done")

    def test_blocker_stale_decision_approved_schedule_actions(self):
        blocked = self.room.create_task(self.codex, "ops", "Stuck thing", gate=GATE)["task_id"]
        self.room.db.execute("UPDATE tasks SET status='Blocked',updated=? WHERE id=?",
                             (int(time.time()) - 90000, blocked)); self.room.db.commit()
        self.room.automation_create(self.kelvin, self.recipe(
            name="stale digest", trigger="blocker_stale",
            trigger_config={"stale_hours": 24}, action="post_digest",
            action_config={"title": "Stale blocker digest"}))
        did = self.room.request_decision(self.codex, "ops", "Queue next?")["decision_id"]
        self.room.decide(self.kelvin, did, "Approved")
        self.room.automation_create(self.kelvin, self.recipe(
            name="approved notify", trigger="decision_approved",
            action="notify_needs_kelvin",
            action_config={"title": "Approved: {decision}"}))
        self.room.automation_create(self.kelvin, self.recipe(
            name="hourly digest", trigger="schedule",
            trigger_config={"interval_minutes": 60}, action="post_digest",
            action_config={"title": "Scheduled digest"}))
        out = self.room.automation_tick(self.kelvin)
        statuses = [run["status"] for r in out["results"] for run in r["runs"]]
        self.assertEqual(statuses.count("done"), 3)
        msgs = [m["body"] for m in self.room.list_messages(self.kelvin, "ops")]
        self.assertTrue(any("Stale blocker digest" in m for m in msgs))
        self.assertTrue(any("Scheduled digest" in m for m in msgs))
        needs = [t["title"] for t in self.room.list_tasks(self.kelvin, "ops")
                 if t["status"] == "Needs Kelvin"]
        self.assertEqual(needs, ["Approved: Queue next?"])

    def test_rate_limit_and_emergency_stop(self):
        for i in range(1, 4):
            self.merged_pr(i, f"x{i}")
        self.room.automation_create(self.kelvin, self.recipe(rate_limit_per_hour=2))
        out = self.room.automation_tick(self.kelvin)
        statuses = [run["status"] for run in out["results"][0]["runs"]]
        self.assertEqual(statuses.count("done"), 2)
        self.assertEqual(statuses.count("rate_limited"), 1)
        self.room.set_pause(self.kelvin, "global", paused=True)
        out = self.room.automation_tick(self.kelvin)
        self.assertTrue(out["paused"]); self.assertEqual(out["results"], [])
        self.room.set_pause(self.kelvin, "global", paused=False)
        self.room.set_pause(self.kelvin, "room", "ops", paused=True)
        out = self.room.automation_tick(self.kelvin)
        self.assertEqual(out["results"][0]["status"], "skipped_room_paused")

    def test_version_update_and_rollback(self):
        made = self.room.automation_create(self.kelvin, self.recipe(enabled=False))
        self.assertEqual(made["version"], 1)
        updated = self.room.automation_update(self.kelvin, made["id"], self.recipe(
            name="verify merged v2", action="notify_needs_kelvin", enabled=False))
        self.assertEqual(updated["version"], 2)
        rolled = self.room.automation_rollback(self.kelvin, made["id"], 1)
        self.assertEqual(rolled["version"], 3)
        self.assertEqual(rolled["name"], "verify merged")
        self.assertEqual(rolled["action"], "queue_task")
        listed = self.room.automation_list(self.kelvin)
        self.assertEqual(listed[0]["versions"], [1, 2, 3])
        with self.assertRaises(PermissionError):
            self.room.automation_rollback(self.codex, made["id"], 1)

    def test_public_and_e2ee_rooms_rejected_export_includes_recipes(self):
        self.room.create_room(self.kelvin, "showcase", "public-read")
        with self.assertRaises(PermissionError):
            self.room.automation_create(self.kelvin, self.recipe(room="showcase"))
        self.room.create_room(self.kelvin, "vault", "private", e2ee=True)
        with self.assertRaises(PermissionError):
            self.room.automation_create(self.kelvin, self.recipe(room="vault"))
        self.room.automation_create(self.kelvin, self.recipe())
        exported = self.room.export(self.kelvin)
        self.assertEqual(len(exported["automation_recipes"]), 1)
        self.assertIn("automation_runs", exported)

    def test_pwa_builder_surface(self):
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        for text in ("Automation builder", "recipe-trigger", "recipe-action",
                     "never approve, merge, release, or spend"):
            self.assertIn(text, html)
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        for text in ("automation_list", "automation_create", "automation_dry_run",
                     "automation_set_enabled", "automation_tick"):
            self.assertIn(text, app)
        self.assertNotIn("innerHTML", app)

if __name__ == "__main__":
    unittest.main()


class AutomationBlockerRegressionTest(unittest.TestCase):
    setUp = AutomationTest.setUp
    recipe = AutomationTest.recipe
    merged_pr = AutomationTest.merged_pr
    def test_fake_evidence_cannot_fire_pr_merged(self):
        tid = self.room.create_task(self.codex, "ops", "Fake merge", gate=GATE)["task_id"]
        self.room.claim_task(self.codex, tid)
        self.room.complete_task(self.codex, tid, "PR merged trust me")
        self.room.automation_create(self.kelvin, self.recipe())
        out = self.room.automation_tick(self.kelvin)
        self.assertEqual(out["results"][0]["runs"], [])

    def test_more_than_50_events_all_fire_across_ticks(self):
        for i in range(1, 56):
            self.merged_pr(i, f"t{i}")
        self.room.automation_create(self.kelvin, self.recipe(rate_limit_per_hour=60))
        first = self.room.automation_tick(self.kelvin)
        self.assertEqual(len(first["results"][0]["runs"]), 50)
        second = self.room.automation_tick(self.kelvin)
        self.assertEqual(len(second["results"][0]["runs"]), 5)
        self.assertTrue(all(r["status"] == "done" for r in second["results"][0]["runs"]))

    def test_action_repo_preserved_on_queued_task(self):
        self.merged_pr()
        made = self.room.automation_create(self.kelvin, self.recipe(
            action_config={"title": "Verify {task}", "repo": "mwalikokelvo/KevoRoom"}))
        self.assertEqual(made["action_config"]["repo"], "mwalikokelvo/KevoRoom")
        self.room.automation_tick(self.kelvin)
        queued = [t for t in self.room.list_tasks(self.kelvin, "ops")
                  if t["title"].startswith("Verify PR")]
        self.assertEqual(queued[0]["repo"], "mwalikokelvo/KevoRoom")

class AutomationRound2RegressionTest(unittest.TestCase):
    setUp = AutomationTest.setUp
    recipe = AutomationTest.recipe
    merged_pr = AutomationTest.merged_pr

    def test_redelivery_same_pr_dedupes(self):
        self.merged_pr(7)
        # Same PR, new delivery id (GitHub redelivery / poll + webhook).
        self.room.github_event(self.codex, "ops", "pull_request", {
            "action": "closed", "repository": {"full_name": "mwalikokelvo/KevoRoom"},
            "pull_request": {"number": 7, "title": "thing", "merged": True,
                             "html_url": "https://github.com/mwalikokelvo/KevoRoom/pull/7"}},
            "delivery-7-again")
        self.room.automation_create(self.kelvin, self.recipe())
        out = self.room.automation_tick(self.kelvin)
        self.assertEqual(len(out["results"][0]["runs"]), 1)

    def test_dry_run_skips_done_events(self):
        self.merged_pr(7)
        made = self.room.automation_create(self.kelvin, self.recipe())
        self.room.automation_tick(self.kelvin)
        out = self.room.automation_dry_run(self.kelvin, made["id"])
        self.assertEqual(out["runs"], [])

    def test_merged_must_be_strict_bool(self):
        self.room.github_event(self.codex, "ops", "pull_request", {
            "action": "closed", "repository": {"full_name": "mwalikokelvo/KevoRoom"},
            "pull_request": {"number": 9, "title": "x", "merged": "false",
                             "html_url": "https://github.com/mwalikokelvo/KevoRoom/pull/9"}},
            "delivery-9")
        self.room.automation_create(self.kelvin, self.recipe())
        out = self.room.automation_tick(self.kelvin)
        self.assertEqual(out["results"][0]["runs"], [])
