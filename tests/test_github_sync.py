import unittest
from kevoroom.core import Room
from kevoroom.github_sync import parse_coordination
from kevoroom.server import dispatch
from kevoroom.prompting import GATE_TEMPLATE as GATE

MD = """# COORDINATION
## Queued (full-in, phased)
1. GitHub sync: import and webhooks.
2. Kelvin PWA.
## In flight
- Partner adapters.
## Done recently
- MVP thin core.
## Human-only
- Releases and spending.
## Notes
- Not imported.
"""

def pr_payload(action="opened", merged=False, number=7, title="GitHub sync"):
    return {"action": action,
            "repository": {"full_name": "mwalikokelvo/KevoRoom"},
            "pull_request": {"number": number, "title": title, "merged": merged,
                             "html_url": f"https://github.com/mwalikokelvo/KevoRoom/pull/{number}"}}

class GitHubSyncTest(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        o = self.room.register_agent("kelvin", "owner", [])
        self.owner = self.room.auth(o["token"]); self.otok = o["token"]
        self.rm = self.room.create_room(self.owner, "ops")["room_id"]

    def test_parse_sections(self):
        items = parse_coordination(MD)
        self.assertEqual([i["status"] for i in items],
                         ["Queued", "Queued", "In flight", "Done", None])
        self.assertNotIn("Not imported.", [i["title"] for i in items])

    def test_import_tasks_decision_provenance_idempotent(self):
        r = self.room.github_import_coordination(self.owner, self.rm, "mwalikokelvo/KevoRoom", MD)
        self.assertEqual((r["created"], r["conflicts"]), (5, []))
        tasks = {t["title"]: t for t in self.room.list_tasks(self.owner, self.rm)}
        self.assertEqual(tasks["Kelvin PWA."]["status"], "Queued")
        self.assertIn("github.com/mwalikokelvo/kevoroom/blob/main/COORDINATION.md",
                      tasks["Kelvin PWA."]["evidence"])
        self.assertEqual(len(self.room.inbox(self.owner)["decisions"]), 1)
        again = self.room.github_import_coordination(self.owner, self.rm, "mwalikokelvo/KevoRoom", MD)
        self.assertEqual((again["created"], again["skipped"]), (0, 5))

    def test_import_moves_status_and_protects_claimed(self):
        self.room.github_import_coordination(self.owner, self.rm, "o/r", MD)
        moved = MD.replace("2. Kelvin PWA.", "").replace(
            "## Done recently", "## Done recently\n- Kelvin PWA.")
        r = self.room.github_import_coordination(self.owner, self.rm, "o/r", moved)
        self.assertEqual(r["updated"], 1)
        # Claimed local work is never overwritten by a re-import.
        t = [t for t in self.room.list_tasks(self.owner, self.rm)
             if t["title"].startswith("GitHub sync")][0]
        # Imported tasks are ungated intake until the gate is attached.
        with self.assertRaises(PermissionError):
            self.room.claim_task(self.owner, t["id"])
        self.room.attach_prompt_gate(self.owner, t["id"], GATE)
        self.room.claim_task(self.owner, t["id"])
        r = self.room.github_import_coordination(
            self.owner, self.rm, "o/r", MD.replace("## Queued", "## Done recently"))
        self.assertTrue(r["conflicts"])
        self.assertEqual(self.room._task(t["id"])["status"], "Claimed")
        self.assertTrue(self.room.github_conflicts(self.owner, self.rm))

    def test_duplicate_untracked_task_conflicts(self):
        self.room.create_task(self.owner, self.rm, "Kelvin PWA.", repo="o/r", gate=GATE)
        r = self.room.github_import_coordination(self.owner, self.rm, "o/r", MD)
        self.assertTrue(any("untracked" in c for c in r["conflicts"]))

    def test_pr_and_check_events_idempotent_never_done(self):
        r = self.room.github_event(self.owner, self.rm, "pull_request", pr_payload(), "d1")
        tid = r["task_id"]
        self.assertEqual(self.room._task(tid)["status"], "In review")
        dup = self.room.github_event(self.owner, self.rm, "pull_request", pr_payload(), "d1")
        self.assertTrue(dup["duplicate"])
        fail = {"action": "completed", "repository": {"full_name": "mwalikokelvo/KevoRoom"},
                "check_run": {"name": "test", "conclusion": "failure",
                              "html_url": "https://github.com/mwalikokelvo/KevoRoom/actions/1",
                              "pull_requests": [{"number": 7}]}}
        self.room.github_event(self.owner, self.rm, "check_run", fail, "d2")
        self.assertEqual(self.room._task(tid)["status"], "Blocked")
        fail["check_run"]["conclusion"] = "success"
        self.room.github_event(self.owner, self.rm, "check_run", fail, "d3")
        self.assertEqual(self.room._task(tid)["status"], "In review")
        self.room.github_event(self.owner, self.rm, "pull_request",
                               pr_payload("closed", merged=True), "d4")
        task = self.room._task(tid)
        self.assertEqual(task["status"], "In review")  # verifier still required
        self.assertIn("awaiting independent verification", task["evidence"])

    def test_polling_stub_with_injected_fetcher(self):
        events = [("pull_request", pr_payload(number=9), "p1"),
                  ("pull_request", pr_payload(number=9), "p1")]
        r = self.room.github_poll(self.owner, self.rm, "mwalikokelvo/KevoRoom",
                                  lambda repo: events)
        self.assertEqual((r["events"], r["duplicates"]), (2, 1))

    def test_writeback_proposal_only_owner_decides(self):
        p = self.room.propose_writeback(self.owner, self.rm, "o/r", "Move task",
                                        "- Kelvin PWA. -> Done", "queue_hygiene")
        self.assertFalse(p["direct_main_write"])
        self.assertTrue(p["branch"].startswith("kevo/coordination-"))
        agent = self.room.register_agent("codex", "builder", ["read", "post", "claim"])
        codex = self.room.auth(agent["token"])
        self.room.add_member(self.owner, self.rm, codex["id"])
        with self.assertRaises(PermissionError):
            self.room.decide_writeback(codex, p["proposal_id"])
        self.assertEqual(self.room.decide_writeback(self.owner, p["proposal_id"])["status"],
                         "Approved")
        with self.assertRaises(ValueError):
            self.room.decide_writeback(self.owner, p["proposal_id"])

    def test_guards_public_secret_bad_repo_and_dispatch(self):
        pub = self.room.create_room(self.owner, "pub", "public-read")["room_id"]
        with self.assertRaises(PermissionError):
            self.room.github_import_coordination(self.owner, pub, "o/r", MD)
        with self.assertRaises(ValueError):
            self.room.github_import_coordination(self.owner, self.rm, "not a repo", MD)
        with self.assertRaises(ValueError):
            self.room.propose_writeback(self.owner, self.rm, "o/r", "x",
                                        "token: abcdefghijklmnop")
        out = dispatch(self.room, self.otok, "github_import_coordination",
                       {"room": self.rm, "repo": "o/r", "markdown": MD})
        self.assertEqual(out["created"], 5)
        exp = self.room.export(self.owner)
        self.assertEqual(len(exp["sync_items"]), 5)


class ReviewRegressionTest(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        o = self.room.register_agent("kelvin", "owner", [])
        self.owner = self.room.auth(o["token"])
        a = self.room.register_agent("codex", "builder", ["read", "post", "claim"])
        self.codex = self.room.auth(a["token"])
        self.rm = self.room.create_room(self.owner, "ops")["room_id"]
        self.room.add_member(self.owner, self.rm, self.codex["id"])

    def test_import_done_capped_unverified_then_other_verifies(self):
        self.room.github_import_coordination(self.codex, self.rm, "o/r",
                                             "## Done recently\n- Shipped it\n")
        t = self.room.list_tasks(self.owner, self.rm)[0]
        self.assertEqual(t["status"], "In review")
        self.assertIn("UNVERIFIED", t["evidence"])
        with self.assertRaises(PermissionError):
            self.room.verify_task(self.codex, t["id"])  # builder cannot verify
        self.assertEqual(self.room.verify_task(self.owner, t["id"])["status"], "Done")
        # Re-import cannot regress Done.
        self.room.github_import_coordination(self.codex, self.rm, "o/r",
                                             "## Queued\n- Shipped it\n")
        self.assertEqual(self.room._task(t["id"])["status"], "Done")

    def test_merged_pr_verifiable_by_other(self):
        r = self.room.github_event(self.codex, self.rm, "pull_request",
                                   pr_payload("closed", merged=True), "m1")
        self.assertEqual(self.room.verify_task(self.owner, r["task_id"])["status"], "Done")

    def test_forged_url_and_delivery_scope_and_kind_transition(self):
        bad = pr_payload(); bad["pull_request"]["html_url"] = "https://evil.example/phish"
        with self.assertRaises(ValueError):
            self.room.github_event(self.codex, self.rm, "pull_request", bad, "x1")
        rm2 = self.room.create_room(self.owner, "ops2")["room_id"]
        self.room.github_event(self.owner, self.rm, "pull_request", pr_payload(), "same")
        r = self.room.github_event(self.owner, rm2, "pull_request", pr_payload(), "same")
        self.assertFalse(r["duplicate"])  # scoped per room
        self.room.github_import_coordination(self.owner, self.rm, "o/r",
                                             "## Human-only\n- Thing\n")
        out = self.room.github_import_coordination(self.owner, self.rm, "o/r",
                                                   "## Queued\n- Thing\n")
        self.assertTrue(out["conflicts"])  # no crash, no orphan

    def test_poll_authorizes_first_and_binds_repo(self):
        outsider = self.room.auth(self.room.register_agent("grok", "builder", ["read", "post", "claim", "verify"])["token"])
        called = []
        with self.assertRaises(PermissionError):
            self.room.github_poll(outsider, self.rm, "o/r",
                                  lambda repo: called.append(repo) or [])
        self.assertEqual(called, [])
        with self.assertRaises(ValueError):
            self.room.github_poll(self.owner, self.rm, "o/r",
                                  lambda repo: [("pull_request", pr_payload(), "z1")])

    def test_event_does_not_regress_claimed(self):
        t = self.room.create_task(self.codex, self.rm, "Work #7", repo="mwalikokelvo/KevoRoom", gate=GATE)
        self.room.claim_task(self.codex, t["task_id"])
        self.room.github_event(self.codex, self.rm, "pull_request", pr_payload(), "c1")
        self.assertEqual(self.room._task(t["task_id"])["status"], "Claimed")
        self.assertTrue(self.room.github_conflicts(self.owner, self.rm))

class Round2RegressionTest(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        self.owner = self.room.auth(self.room.register_agent("kelvin", "owner", [])["token"])
        self.codex = self.room.auth(self.room.register_agent("codex", "builder", ["read", "post", "claim"])["token"])
        self.grok = self.room.auth(self.room.register_agent("grok", "builder", ["read", "post", "claim", "verify"])["token"])
        self.rm = self.room.create_room(self.owner, "ops")["room_id"]
        for a in (self.codex, self.grok):
            self.room.add_member(self.owner, self.rm, a["id"])

    def test_assertor_cannot_verify_import_update_or_pr_event(self):
        self.room.github_import_coordination(self.codex, self.rm, "o/r", "## Queued\n- Thing\n")
        self.room.github_import_coordination(self.grok, self.rm, "o/r", "## Done recently\n- Thing\n")
        t = self.room.list_tasks(self.owner, self.rm)[0]
        self.assertEqual(t["owner_id"], self.grok["id"])
        with self.assertRaises(PermissionError):
            self.room.verify_task(self.grok, t["id"])
        # PR-event path
        self.room.github_import_coordination(self.codex, self.rm, "mwalikokelvo/KevoRoom",
                                             "## Queued\n- Work #7\n")
        r = self.room.github_event(self.grok, self.rm, "pull_request",
                                   pr_payload("closed", merged=True), "r2a")
        with self.assertRaises(PermissionError):
            self.room.verify_task(self.grok, r["task_id"])
        self.assertEqual(self.room.verify_task(self.owner, r["task_id"])["status"], "Done")

    def test_null_owner_link_and_done_alias_and_ref_scan(self):
        t = self.room.create_task(self.codex, self.rm, "Work #7", repo="mwalikokelvo/KevoRoom", gate=GATE)
        r = self.room.github_event(self.codex, self.rm, "pull_request",
                                   pr_payload("closed", merged=True), "r2b")
        self.assertEqual(self.room._task(r["task_id"])["owner_id"], self.codex["id"])
        self.assertEqual(self.room.verify_task(self.owner, r["task_id"])["status"], "Done")
        self.room.github_import_coordination(self.codex, self.rm, "o/r", "## Done recently\n- Shipped it\n")
        shipped = [x for x in self.room.list_tasks(self.owner, self.rm)
                   if x["title"] == "Shipped it"][0]
        self.room.verify_task(self.owner, shipped["id"])
        self.room.github_import_coordination(self.codex, self.rm, "o/r", "## Done\n- Shipped it!\n")
        self.assertEqual(self.room._task(shipped["id"])["status"], "Done")
        with self.assertRaises(ValueError):
            self.room.github_import_coordination(self.owner, self.rm, "o/r",
                                                 "## Queued\n- X\n", ref="ghp_" + "A" * 30)

    def test_ambiguous_and_evidence_boundary_and_check_create(self):
        self.room.create_task(self.codex, self.rm, "A #7", repo="mwalikokelvo/KevoRoom", gate=GATE)
        self.room.create_task(self.codex, self.rm, "B #7", repo="mwalikokelvo/KevoRoom", gate=GATE)
        r = self.room.github_event(self.codex, self.rm, "pull_request", pr_payload(), "r2c")
        self.assertIsNone(r["task_id"])
        self.assertTrue(self.room.github_conflicts(self.owner, self.rm))
        check = {"action": "completed", "repository": {"full_name": "o/r"},
                 "check_run": {"name": "test", "conclusion": "success",
                               "html_url": "https://github.com/o/r/actions/1",
                               "pull_requests": [{"number": 99}]}}
        r = self.room.github_event(self.codex, self.rm, "check_run", check, "r2d")
        self.assertEqual(self.room._task(r["task_id"])["status"], "Queued")


class Round3RegressionTest(unittest.TestCase):
    def test_check_failure_cannot_launder_real_evidence(self):
        room = Room(":memory:")
        owner = room.auth(room.register_agent("kelvin", "owner", [])["token"])
        codex = room.auth(room.register_agent("codex", "builder", ["read", "post", "claim"])["token"])
        grok = room.auth(room.register_agent("grok", "builder", ["read", "post", "claim", "verify"])["token"])
        rm = room.create_room(owner, "ops")["room_id"]
        for a in (codex, grok): room.add_member(owner, rm, a["id"])
        t = room.create_task(codex, rm, "Work #7", repo="mwalikokelvo/KevoRoom", gate=GATE)
        room.claim_task(codex, t["task_id"])
        room.complete_task(codex, t["task_id"], evidence="real proof")
        fail = {"action": "completed", "repository": {"full_name": "mwalikokelvo/KevoRoom"},
                "check_run": {"name": "test", "conclusion": "failure",
                              "html_url": "https://github.com/mwalikokelvo/KevoRoom/actions/1",
                              "pull_requests": [{"number": 7}]}}
        room.github_event(grok, rm, "check_run", fail, "r3a")
        task = room._task(t["task_id"])
        self.assertEqual((task["status"], task["evidence"]), ("In review", "real proof"))
        self.assertTrue(room.github_conflicts(owner, rm))
        # Alphanumeric boundary: #7abc is not PR #7.
        room.create_task(codex, rm, "Other #7abc", repo="o/r", gate=GATE)
        r = room.github_event(codex, rm, "pull_request",
                              {"action": "opened", "repository": {"full_name": "o/r"},
                               "pull_request": {"number": 7, "title": "x",
                                                "html_url": "https://github.com/o/r/pull/7"}}, "r3b")
        self.assertNotEqual(room._task(r["task_id"])["title"], "Other #7abc")


class Round4RegressionTest(unittest.TestCase):
    def test_blocked_real_evidence_cannot_be_laundered(self):
        room = Room(":memory:")
        owner = room.auth(room.register_agent("kelvin", "owner", [])["token"])
        codex = room.auth(room.register_agent("codex", "builder", ["read", "post", "claim"])["token"])
        grok = room.auth(room.register_agent("grok", "builder", ["read", "post", "claim", "verify"])["token"])
        rm = room.create_room(owner, "ops")["room_id"]
        for a in (codex, grok): room.add_member(owner, rm, a["id"])
        t = room.create_task(codex, rm, "Work #7", repo="mwalikokelvo/KevoRoom", gate=GATE)
        room.claim_task(codex, t["task_id"])
        room.complete_task(codex, t["task_id"], evidence="real proof")
        room.verify_task(owner, t["task_id"], approve=False)  # Blocked
        room.github_event(grok, rm, "pull_request", pr_payload("closed", merged=True), "r4a")
        task = room._task(t["task_id"])
        self.assertEqual((task["status"], task["owner_id"], task["evidence"]),
                         ("Blocked", codex["id"], "real proof"))
        self.assertTrue(room.github_conflicts(owner, rm))
        with self.assertRaises(PermissionError):
            room.verify_task(codex, t["task_id"])  # builder still cannot verify

if __name__ == "__main__":
    unittest.main()
