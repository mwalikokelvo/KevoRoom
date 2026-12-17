import unittest
from kevoroom.desk import (EscHandler, ScreenDedup, UpdateGate,
    WorkflowReplay, check_drift, first_run_test, local_command,
    sign_workflow, strip_env, what_leaves)

class Clock:
    def __init__(self): self.t = 0.0
    def __call__(self): return self.t
    def sleep(self, s): self.t += s

SIGNING = "unit-test-signing-value"
WF = {"name": "invoice", "steps": [
    {"kind": "act", "title": "Open {{app}}"},
    {"kind": "wait", "seconds": 2},
    {"kind": "expect", "text": "Invoice {{num}}", "timeout_s": 5},
    {"kind": "act", "title": "Send the invoice"},
]}

class WorkflowTests(unittest.TestCase):
    def test_dry_run_plans_and_parks_approval(self):
        clock = Clock()
        replay = WorkflowReplay(probe=lambda: {"text": "Invoice 7 ready"},
                                now=clock, sleep=clock.sleep)
        out = replay.run(WF, {"app": "Mail", "num": 7})
        self.assertEqual(out["state"], "needs-approval")
        self.assertEqual([s["status"] for s in out["steps"]],
                         ["planned", "would-wait", "met", "needs-approval"])
        self.assertEqual(clock.t, 0.0)  # dry-run never sleeps
    def test_unknown_variable_and_secret_refused(self):
        replay = WorkflowReplay()
        with self.assertRaises(ValueError):
            replay.run(WF, {"app": "Mail"})
        with self.assertRaises(ValueError):
            replay.run(WF, {"app": "sk-" + "a" * 16, "num": 1})
    def test_live_needs_signature_and_approval(self):
        clock, acted = Clock(), []
        replay = WorkflowReplay(
            executor=lambda step: acted.append(step["title"]) or True,
            probe=lambda: {"text": "Invoice 7"}, now=clock,
            sleep=clock.sleep)
        variables = {"app": "Mail", "num": 7}
        with self.assertRaises(ValueError):
            replay.run(WF, variables, acts=True)
        sig = sign_workflow(WF, SIGNING)
        out = replay.run(WF, variables, acts=True, secret=SIGNING,
                         signature=sig, approve_step=3)
        self.assertEqual(out["state"], "done")
        self.assertEqual(acted, ["Open Mail", "Send the invoice"])
        tampered = dict(WF, name="other")
        with self.assertRaises(ValueError):
            replay.run(tampered, variables, acts=True,
                       secret=SIGNING, signature=sig)
    def test_expect_waits_then_unmet(self):
        clock, screens = Clock(), iter(["loading", "loading", "ready"])
        replay = WorkflowReplay(
            probe=lambda: {"text": next(screens, "ready")},
            now=clock, sleep=clock.sleep)
        wf = {"steps": [{"kind": "expect", "text": "ready",
                         "timeout_s": 5}]}
        # dry-run checks once only
        self.assertEqual(replay.run(wf)["state"], "expect-unmet")
    def test_drift_refused(self):
        replay = WorkflowReplay()
        wf = {"steps": [{"kind": "act", "title": "Click Save",
                         "target": [100, 100], "observed": [200, 100]}]}
        out = replay.run(wf)
        self.assertEqual(out["state"], "drift-refused")
        self.assertTrue(check_drift([0, 0], [3, 4])["ok"])

class SurfaceTests(unittest.TestCase):
    def test_what_leaves(self):
        rows = what_leaves()["rows"]
        self.assertEqual(rows[0]["provider"], "local")
        live = what_leaves("live-stream")
        self.assertIn("even silent", live["screen"])
        with self.assertRaises(ValueError):
            what_leaves("nope")
    def test_strip_env_names_only(self):
        child, removed = strip_env({"PATH": "/bin", "OPENAI_API_KEY": "x",
            "MY_TOKEN": "y", "EDITOR": "vi", "AWS_SECRET_ACCESS_KEY": "z"})
        self.assertEqual(removed, ["AWS_SECRET_ACCESS_KEY", "MY_TOKEN",
                                   "OPENAI_API_KEY"])
        self.assertEqual(child, {"PATH": "/bin", "EDITOR": "vi"})
    def test_dedup(self):
        clock = Clock()
        dedup = ScreenDedup(now=clock)
        self.assertTrue(dedup.check("hello  world", "w1")["send"])
        self.assertFalse(dedup.check("hello world", "w1")["send"])
        self.assertTrue(dedup.check("hello world", "w2")["send"])
        clock.t += 31
        self.assertEqual(dedup.check("hello world", "w2")["reason"],
                         "stale")
    def test_local_commands_exact(self):
        self.assertEqual(local_command("Scroll down.")["action"], "scroll")
        self.assertEqual(local_command("click 12")["args"]["number"], 12)
        self.assertFalse(local_command("scroll down and send it")["local"])
    def test_esc_stop_then_hide(self):
        clock = Clock()
        esc = EscHandler(now=clock)
        self.assertEqual(esc.press()["action"], "stop")
        clock.t += 1
        self.assertEqual(esc.press()["action"], "hide")
        self.assertTrue(esc.summon()["visible"])
        clock.t += 10
        self.assertEqual(esc.press()["action"], "stop")
    def test_update_gate(self):
        gate = UpdateGate()
        gate.offer("1.2.3", "a" * 64)
        self.assertEqual(gate.approve_download(True)["state"],
                         "download-approved")
        with self.assertRaises(ValueError):
            gate.downloaded("b" * 64)
        gate.offer("1.2.3", "a" * 64)
        gate.approve_download(True)
        gate.downloaded("a" * 64)
        self.assertEqual(gate.approve_restart(False)["state"],
                         "postponed")
        self.assertFalse(gate.snapshot()["auto_download"])
    def test_first_run_no_account(self):
        out = first_run_test([{"name": "Hello"}])
        self.assertTrue(out["ok"] and not out["account"]
                        and not out["network"] and out["model_calls"] == 0)
        self.assertEqual(first_run_test()["source"], "local-overlay")

if __name__ == "__main__":
    unittest.main()
