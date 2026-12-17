import unittest

from kevoroom import Room
from kevoroom.factory import route_lenses
from kevoroom.prompting import GATE_TEMPLATE as GATE
from kevoroom.server import TOOLS, dispatch

PASS = {"command": "python -m unittest", "result": "pass",
        "guard": "pass"}
SHA = "a" * 40
SHA2 = "b" * 40
CRITERIA = ["parses the file", "no data loss"]


class FactoryTest(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        k = self.r.register_agent("owner", "owner")
        self.owner = self.r.auth(k["token"]); self.owner_token = k["token"]
        b = self.r.register_agent("builder", "builder",
                                  ["read", "post", "claim"])
        self.builder = self.r.auth(b["token"])
        self.reviewers = []
        self.r.create_room(self.owner, "ops")
        self.r.add_member(self.owner, "ops", b["agent_id"])
        for name in ("rev1", "rev2", "rev3", "rev4"):
            v = self.r.register_agent(name, "reviewer",
                                      ["read", "post", "verify"])
            self.r.add_member(self.owner, "ops", v["agent_id"])
            self.reviewers.append(self.r.auth(v["token"]))
        self.n = 0

    def job(self, surfaces=("parser",), risk="normal",
            criteria=CRITERIA, title=None):
        self.n += 1
        t = self.r.create_task(self.owner, "ops",
                               title or f"Job {self.n}",
                               repo="KevoRoom", gate=GATE)
        self.r.claim_task(self.builder, t["task_id"])
        self.r.factory_start(self.builder, t["task_id"], list(surfaces),
                             ["local only"], list(criteria), risk)
        return t["task_id"]

    def verdict(self, tid, lens, verdict="PASS", sha=SHA, who=0,
                **kw):
        kw.setdefault("evidence", "read the diff, ran the tests")
        return self.r.factory_verdict(self.reviewers[who], tid, lens,
                                      verdict, sha, **kw)

    def test_routing_parser_ui_high_risk_and_typo(self):
        self.assertEqual(route_lenses(["parser"]), ["code"])
        self.assertEqual(route_lenses(["ui", "auth"]),
                         ["code", "security", "ux", "ui"])
        self.assertEqual(route_lenses(["docs"], "high"),
                         ["code", "security"])
        self.assertEqual(route_lenses(["access"]), ["code", "security"])
        tid = self.job()
        job = self.r.factory_job(self.owner, tid)
        self.assertEqual(job["lenses"]["ui"], "n/a")  # never faked PASS
        t = self.r.create_task(self.owner, "ops", "Typo", gate=GATE)
        self.r.claim_task(self.builder, t["task_id"])
        with self.assertRaises(ValueError):  # typo can't drop security
            self.r.factory_start(self.builder, t["task_id"], ["secretz"], [], ["x"])

    def test_start_guards(self):
        ungated = self.r.create_task(self.owner, "ops", "Intake")
        with self.assertRaises((ValueError, PermissionError)):
            self.r.factory_start(self.builder, ungated["task_id"],
                                 ["core"], [], ["x"])
        tid = self.job()
        with self.assertRaises(ValueError):  # one job per task
            self.r.factory_start(self.builder, tid, ["core"], [], ["x"])
        t = self.r.create_task(self.owner, "ops", "No criteria", gate=GATE)
        self.r.claim_task(self.builder, t["task_id"])
        with self.assertRaises(ValueError):
            self.r.factory_start(self.builder, t["task_id"], ["core"],
                                 [], [])
        with self.assertRaises(PermissionError):  # not the builder
            self.r.factory_start(self.reviewers[0], t["task_id"],
                                 ["core"], [], ["x"])

    def test_red_checks_refused_and_sha_pinned(self):
        tid = self.job()
        for checks in ({**PASS, "result": "fail"}, {**PASS, "guard": "red"},
                       {"command": "x", "result": "pass"}):
            with self.assertRaises(ValueError):
                self.r.factory_submit(self.builder, tid, SHA, checks)
        self.assertEqual(self.r.factory_job(self.owner, tid)["state"],
                         "building")
        self.r.factory_submit(self.builder, tid, SHA, PASS)
        with self.assertRaises(ValueError):  # stale SHA never counts
            self.verdict(tid, "code", sha=SHA2)
        with self.assertRaises(PermissionError):  # builder self-review
            self.r.factory_verdict(self.builder, tid, "code", "PASS",
                                   SHA, evidence="trust me")
        with self.assertRaises(ValueError):  # CHANGES needs findings
            self.verdict(tid, "code", "CHANGES")
        with self.assertRaises(ValueError):  # n/a lens
            self.verdict(tid, "ui")

    def test_wait_all_pending_named_duplicate_refused(self):
        tid = self.job(("ui", "auth"))
        self.r.factory_submit(self.builder, tid, SHA, PASS)
        for i, lens in enumerate(("code", "security", "ux")):
            out = self.verdict(tid, lens, who=i,
                               criteria_met=CRITERIA if i == 0 else None)
        self.assertEqual(out["state"], "in_review")  # 3 of 4 is not done
        self.assertEqual(out["pending"], ["ui"])
        self.assertEqual(out["lenses"]["ui"], "pending")
        with self.assertRaises(ValueError):  # no overwrite
            self.verdict(tid, "code", who=3)
        out = self.verdict(tid, "ui", who=3,
                           evidence="screenshots desktop+mobile in PR")
        self.assertEqual(out["state"], "passed")
        self.assertIn("UNVERIFIED", out["ui_note"])
        # Passed is not merged: task still In review for verify/Gate.
        self.assertEqual(self.r._task(tid)["status"], "In review")

    def test_cap_then_auto_card_and_owner_rework_fresh_cap(self):
        tid = self.job()
        for round_no, sha in enumerate((SHA, SHA2, "c" * 40), 1):
            self.r.factory_submit(self.builder, tid, sha, PASS)
            out = self.verdict(tid, "code", "CHANGES", sha=sha,
                               findings=["drops a row"],
                               criteria_met=["parses the file"],
                               criteria_unmet=["no data loss"])
            if round_no < 3:
                self.assertEqual((out["state"], out["reworks"]),
                                 ("rework", round_no))
                self.assertEqual(self.r._task(tid)["status"], "Claimed")
        self.assertEqual(out["state"], "needs_human")
        card = out["card"]
        self.assertIn("cap exhausted", card["why"])
        self.assertEqual(card["criteria_met"], ["parses the file"])
        self.assertEqual(card["criteria_unmet"], ["no data loss"])
        self.assertEqual(card["findings"], {"code": ["drops a row"]})
        self.assertTrue(any("no data loss" in q
                            for q in card["questions"]))
        self.assertEqual(len(card["rounds"]), 3)
        with self.assertRaises(ValueError):  # generic decide can't strand it
            self.r.decide(self.owner, out["decision_id"], "Approved")
        with self.assertRaises(PermissionError):  # non-owner
            self.r.factory_decide(self.reviewers[0], tid, "approve")
        with self.assertRaises(ValueError):  # rework needs a note
            self.r.factory_decide(self.owner, tid, "rework")
        out = self.r.factory_decide(self.owner, tid, "rework",
                                    "keep the last row, add a test")
        self.assertEqual((out["state"], out["reworks"]), ("rework", 0))
        self.assertEqual(out["card"]["owner_note"],
                         "keep the last row, add a test")
        row = self.r.db.execute(
            "SELECT outcome FROM decisions WHERE outcome LIKE "
            "'factory:%'").fetchone()
        self.assertIn("keep the last row", row[0])  # immutable record

    def test_all_pass_escalation_surface_still_needs_human(self):
        tid = self.job(("signing",))
        self.r.factory_submit(self.builder, tid, SHA, PASS)
        self.verdict(tid, "code", criteria_met=CRITERIA)
        out = self.verdict(tid, "security", who=1,
                           criteria_met=CRITERIA)
        self.assertEqual(out["state"], "needs_human")
        self.assertEqual(out["card"]["escalation_surfaces"], ["signing"])
        self.assertTrue(any("signing" in q
                            for q in out["card"]["questions"]))
        out = self.r.factory_decide(self.owner, tid, "approve")
        self.assertEqual(out["state"], "passed")
        self.assertEqual(self.r._task(tid)["status"], "In review")

    def test_criteria_unmet_wins(self):
        tid = self.job(("auth",))
        self.r.factory_submit(self.builder, tid, SHA, PASS)
        self.verdict(tid, "code", criteria_met=CRITERIA)
        out = self.verdict(tid, "security", "CHANGES", who=1,
                           findings=["leaks on error"],
                           criteria_unmet=["no data loss"])
        self.assertEqual(out["criteria_met"], ["parses the file"])
        self.assertEqual(out["criteria_unmet"], ["no data loss"])
        self.assertEqual(out["state"], "rework")
        self.assertEqual(out["findings"],
                         [{"lens": "security",
                           "finding": "leaks on error"}])

    def test_builder_ask_approve_resumes_no_lens_bypass(self):
        tid = self.job(("auth",))
        self.r.factory_submit(self.builder, tid, SHA, PASS)
        self.verdict(tid, "code")
        out = self.r.factory_escalate(
            self.builder, tid, ["Keep the old token format?"])
        self.assertEqual(out["state"], "needs_human")
        self.assertIn("Keep the old token format?",
                      out["card"]["questions"])
        out = self.r.factory_decide(self.owner, tid, "approve", "yes")
        self.assertEqual(out["state"], "in_review")  # not passed
        self.assertEqual(out["pending"], ["security"])

    def test_public_room_refused(self):
        self.r.create_room(self.owner, "pub", visibility="public-join")
        t = self.r.create_task(self.owner, "ops", "Moved", gate=GATE)
        self.r.claim_task(self.builder, t["task_id"])
        pub = self.r._room("pub")["id"]
        self.r.db.execute("UPDATE tasks SET room_id=? WHERE id=?",
                          (pub, t["task_id"])); self.r.db.commit()
        with self.assertRaises(PermissionError):
            self.r.factory_start(self.builder, t["task_id"], ["core"],
                                 [], ["x"])

    def test_board_export_dashboard_and_server_tools(self):
        tid = self.job(("ui",))
        self.r.factory_submit(self.builder, tid, SHA, PASS)
        self.verdict(tid, "code", criteria_met=["parses the file"])
        board = self.r.factory_board(self.owner)
        item = board["jobs_by_state"]["in_review"][0]
        self.assertEqual(item["pending"], ["ux", "ui"])
        with self.assertRaises(PermissionError):
            self.r.factory_board(self.builder)
        md = self.r.factory_export(self.owner, tid)["markdown"]
        for needle in ("## Round 1 · code: PASS", SHA,
                       "- [x] parses the file", "- [ ] no data loss",
                       "Pending lenses: ux, ui", "never merges",
                       "local only"):
            self.assertIn(needle, md)
        dash = self.r.dashboard(self.owner)
        card = [t for t in dash["in_flight"] if t["id"] == tid][0]
        self.assertEqual(card["factory"]["lenses"]["security"], "n/a")
        for tool in ("factory_start", "factory_submit",
                     "factory_verdict", "factory_escalate",
                     "factory_decide", "factory_job", "factory_board",
                     "factory_export"):
            self.assertIn(tool, TOOLS)
        out = dispatch(self.r, self.owner_token, "factory_board", {})
        self.assertIn("in_review", out["jobs_by_state"])
        out = dispatch(self.r, self.owner_token, "factory_export",
                       {"task_id": tid})
        self.assertIn("Factory job", out["markdown"])

    def test_no_bypass_through_plain_verify_or_pass_unmet(self):
        tid = self.job(("auth",))
        self.r.factory_submit(self.builder, tid, SHA, PASS)
        with self.assertRaises(ValueError):  # lenses still pending
            self.r.verify_task(self.reviewers[0], tid)
        with self.assertRaises(ValueError):
            self.verdict(tid, "code", criteria_unmet=["no data loss"])
        self.verdict(tid, "code", criteria_met=CRITERIA)
        self.verdict(tid, "security", who=1)
        self.assertEqual(
            self.r.verify_task(self.reviewers[0], tid)["status"], "Done")

    def test_two_caps_title_cap_card_and_generic_fallback(self):
        # Two acronyms pass task creation; the generated why must
        # not add a third caps word and strand a committed verdict.
        tid = self.job(title="Fix PDF OCR parser")
        for sha in (SHA, SHA2, "c" * 40):
            self.r.factory_submit(self.builder, tid, sha, PASS)
            out = self.verdict(tid, "code", "CHANGES", sha=sha,
                               findings=["drops a row"],
                               criteria_unmet=["no data loss"])
        self.assertEqual(out["state"], "needs_human")
        self.assertIn("cap exhausted", out["card"]["why"])
        self.assertTrue(out["decision_id"])
        question = self.r.db.execute(
            "SELECT question FROM decisions WHERE id=?",
            (out["decision_id"],)).fetchone()[0]
        self.assertIn("Fix PDF OCR parser", question)
        # A title the decision gate still rejects (legacy/imported,
        # set behind creation validation) falls back to task id.
        tid2 = self.job()
        self.r.db.execute("UPDATE tasks SET title=? WHERE id=?",
                          ("Fix PDF OCR TIFF parser", tid2))
        self.r.db.commit()
        out = self.r.factory_escalate(self.builder, tid2,
                                      ["Which format first?"])
        self.assertEqual(out["state"], "needs_human")
        question = self.r.db.execute(
            "SELECT question FROM decisions WHERE id=?",
            (out["decision_id"],)).fetchone()[0]
        self.assertIn(tid2, question)
        self.assertNotIn("TIFF", question)

    def test_plain_complete_refused_for_factory_job(self):
        tid = self.job()
        with self.assertRaisesRegex(ValueError, "factory_submit"):
            self.r.complete_task(self.builder, tid, evidence="done")
        self.assertEqual(self.r._task(tid)["status"], "Claimed")
        self.assertEqual(self.r.factory_job(self.owner, tid)["state"],
                         "building")
        self.r.factory_submit(self.builder, tid, SHA, PASS)  # internal
        self.verdict(tid, "code", "CHANGES", findings=["drops a row"])
        with self.assertRaisesRegex(ValueError, "factory_submit"):
            self.r.complete_task(self.builder, tid, evidence="done")
        out = self.r.factory_submit(self.builder, tid, SHA2, PASS)
        self.assertEqual((out["state"], out["round"]),
                         ("in_review", 2))

    def test_all_pass_unconfirmed_criteria_refused_round_open(self):
        tid = self.job(("auth",))
        self.r.factory_submit(self.builder, tid, SHA, PASS)
        self.verdict(tid, "code")  # incomplete: allowed, pending named
        for met in (None, ["parses the file"]):  # zero, then partial
            with self.assertRaisesRegex(ValueError, "never confirmed"):
                self.verdict(tid, "security", who=1, criteria_met=met)
            job = self.r.factory_job(self.owner, tid)
            self.assertEqual(job["state"], "in_review")  # not passed
            self.assertEqual(job["pending"], ["security"])  # resubmittable
        out = self.verdict(tid, "security", who=1, criteria_met=CRITERIA)
        self.assertEqual(out["state"], "passed")
        self.assertEqual(out["criteria_unmet"], [])

    def test_existing_verify_path_unchanged(self):
        t = self.r.create_task(self.owner, "ops", "Plain", gate=GATE)
        self.r.claim_task(self.builder, t["task_id"])
        self.r.complete_task(self.builder, t["task_id"],
                             evidence="PR green")
        self.assertEqual(
            self.r.verify_task(self.reviewers[0], t["task_id"])["status"],
            "Done")
        d = self.r.request_decision(self.builder, "ops", "Release?")
        self.assertTrue(self.r.decide(self.owner, d["decision_id"],
                                      "Approved")["ok"])


if __name__ == "__main__":
    unittest.main()
