import hashlib
import unittest

from kevoroom.orchestration import plan_mission, record_event, resume_mission

TEAM = [
    {"role": "orchestrator", "agent": "lead", "model": "model-a"},
    {"role": "coder", "agent": "builder", "model": "model-b",
     "fallback": [{"model": "model-b2", "tier": "private"}]},
    {"role": "reviewer", "agent": "critic", "model": "model-c"},
    {"role": "merger", "agent": "lander", "model": "model-a"},
]


def plan(**kw):
    return plan_mission("ship the slice", "thread-42", TEAM, **kw)


class OrchestrationTests(unittest.TestCase):
    def test_dispatch_roles_worktrees_and_result_routing(self):
        m = plan()
        self.assertEqual([t["role"] for t in m["tasks"]],
                         ["orchestrator", "coder", "reviewer", "merger"])
        self.assertEqual(len({t["worktree"] for t in m["tasks"]}), 4)
        self.assertTrue(all(t["result_to_thread"] == "thread-42" for t in m["tasks"]))
        self.assertEqual(m["result_routing"]["return_to_thread"], "thread-42")
        coder = m["tasks"][1]
        self.assertEqual(coder["fallback_chain"],
                         [{"model": "model-b2", "tier": "private"}])

    def test_reviewer_must_be_different_model_than_coder(self):
        team = [dict(e) for e in TEAM]
        team[2]["model"] = "model-b"
        with self.assertRaisesRegex(ValueError, "different model"):
            plan_mission("j", "t", team)

    def test_merger_gate_full_suite_green_reviewed(self):
        gate = plan()["tasks"][-1]["gate"]
        self.assertTrue(gate["full_suite_required"])
        self.assertTrue(gate["merge_only_green_and_reviewed"])
        self.assertTrue(gate["one_at_a_time"])

    def test_private_work_never_falls_back_to_public(self):
        team = [dict(e) for e in TEAM]
        team[1] = {**team[1], "fallback": [{"model": "free-x", "tier": "public"}]}
        with self.assertRaisesRegex(ValueError, "never falls back"):
            plan_mission("j", "t", team)

    def test_secret_fields_refused_never_seen(self):
        team = [dict(e) for e in TEAM]
        team[1] = {**team[1], "api_key": "should-not-be-here"}
        with self.assertRaisesRegex(ValueError, "secret field refused"):
            plan_mission("j", "t", team)
        self.assertEqual(plan()["approval"],
                         {"actions": ["approve", "reject"],
                          "secret_fields_seen": False})

    def test_memory_injected_with_receipt(self):
        m = plan(learned_rules=["merge only green", "one PR at a time"])
        self.assertEqual(m["memory_receipt"]["rule_count"], 2)
        block = "- merge only green\n- one PR at a time"
        self.assertEqual(m["memory_receipt"]["rules_sha256"],
                         hashlib.sha256(block.encode()).hexdigest())
        self.assertTrue(all(t["memory_block"] == block for t in m["tasks"]))
        self.assertEqual(len(m["memory_receipt"]["injected_into"]), 4)

    def test_dead_mission_resumes_from_event_log(self):
        m = plan()
        ids = [t["task_id"] for t in m["tasks"]]
        m = record_event(m, "task_completed", ids[0])
        m = record_event(m, "task_completed", ids[1])
        state = resume_mission(m)
        self.assertEqual(state["status"], "running")
        self.assertEqual(state["next_task"], ids[2])  # reviewer, deps done
        self.assertFalse(state["needs_you"])

    def test_failed_task_blocks_and_needs_you(self):
        m = plan()
        ids = [t["task_id"] for t in m["tasks"]]
        m = record_event(m, "task_completed", ids[0])
        m = record_event(m, "task_failed", ids[1])
        state = resume_mission(m)
        self.assertEqual(state["status"], "blocked")
        self.assertTrue(state["needs_you"])
        self.assertIsNone(state["next_task"])

    def test_routine_paced_against_quota_window(self):
        m = plan(routine={"interval_minutes": 60, "window_minutes": 480,
                          "quota_per_window": 80})
        self.assertEqual(m["routine"]["max_runs_per_window"], 8)
        self.assertEqual(m["routine"]["quota_per_run"], 10)
        self.assertEqual(m["routine"]["on_quota_exhausted"],
                         "pause_until_next_window")
        with self.assertRaisesRegex(ValueError, "at least 5"):
            plan(routine={"interval_minutes": 1, "window_minutes": 480,
                          "quota_per_window": 80})


if __name__ == "__main__":
    unittest.main()
