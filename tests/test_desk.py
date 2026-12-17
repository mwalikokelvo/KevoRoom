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
        sig = sign_workflow(WF, SIGNING, variables)
        parked = replay.run(WF, variables, acts=True, secret=SIGNING,
                            signature=sig)
        self.assertEqual(parked["state"], "needs-approval")
        self.assertEqual(acted, ["Open Mail"])
        out = replay.approve_pending(True)
        self.assertEqual(out["state"], "done")
        # earlier steps never re-run on resume
        self.assertEqual(acted, ["Open Mail", "Send the invoice"])
        # variables are signed: swapping them breaks the signature
        with self.assertRaises(ValueError):
            replay.run(WF, {"app": "Other", "num": 7}, acts=True,
                       secret=SIGNING, signature=sig)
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
    def test_expect_absent_without_probe_never_met(self):
        wf = {"steps": [{"kind": "expect", "absent": "Error",
                         "timeout_s": 0}]}
        # dry-run: no probe means no evidence, not an empty screen
        out = WorkflowReplay().run(wf)
        self.assertEqual(out["state"], "expect-unmet")
        self.assertEqual(out["steps"][0]["status"], "unmet")
        # a probe with no observation is the same
        out = WorkflowReplay(probe=lambda: None).run(wf)
        self.assertEqual(out["state"], "expect-unmet")
        # an observation with no fields is not an empty screen either
        out = WorkflowReplay(probe=lambda: {}).run(wf)
        self.assertEqual(out["state"], "expect-unmet")
        # an actually-observed empty screen can satisfy absent
        out = WorkflowReplay(probe=lambda: "").run(wf)
        self.assertEqual(out["state"], "done")
        out = WorkflowReplay(probe=lambda: {"text": ""}).run(wf)
        self.assertEqual(out["state"], "done")
    def test_live_expect_without_probe_rejected_before_acting(self):
        acted = []
        wf = {"steps": [{"kind": "act", "title": "Open Mail"},
                        {"kind": "expect", "absent": "Error",
                         "timeout_s": 0}]}
        replay = WorkflowReplay(
            executor=lambda step: acted.append(step) or True)
        sig = sign_workflow(wf, SIGNING)
        with self.assertRaises(ValueError):
            replay.run(wf, acts=True, secret=SIGNING, signature=sig)
        self.assertEqual(acted, [])  # rejected before any live step
        # live without expect steps still runs probe-less
        plain = {"steps": [{"kind": "act", "title": "Open Mail"}]}
        sig = sign_workflow(plain, SIGNING)
        out = replay.run(plain, acts=True, secret=SIGNING,
                         signature=sig)
        self.assertEqual(out["state"], "done")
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
            "MY_TOKEN": "y", "EDITOR": "vi", "AWS_SECRET_ACCESS_KEY": "z",
            "DATABASE_URL": "postgres://u:p@h/db", "GITHUB_PAT": "g",
            "HTTP_PROXY": "http://u:p@h", "SENTRY_DSN": "d"})
        self.assertEqual(child, {"PATH": "/bin", "EDITOR": "vi"})
        for name in ("DATABASE_URL", "GITHUB_PAT", "HTTP_PROXY",
                     "SENTRY_DSN", "OPENAI_API_KEY"):
            self.assertIn(name, removed)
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
        with self.assertRaises(ValueError):  # re-offer mid-flight
            gate.offer("9.9.9", "c" * 64)
        with self.assertRaises(ValueError):  # approval bound to offer
            gate.approve_download(True, "9.9.9", "c" * 64)
        self.assertEqual(
            gate.approve_download(True, "1.2.3", "a" * 64)["state"],
            "download-approved")
        with self.assertRaises(ValueError):
            gate.downloaded("b" * 64)
        gate.offer("1.2.3", "a" * 64)
        gate.approve_download(True, "1.2.3", "a" * 64)
        gate.downloaded("a" * 64)
        self.assertEqual(
            gate.approve_restart(False, "1.2.3", "a" * 64)["state"],
            "postponed")
        self.assertFalse(gate.snapshot()["auto_download"])
    def test_first_run_no_account(self):
        out = first_run_test([{"name": "Hello"}])
        self.assertTrue(out["ok"] and not out["account"]
                        and not out["network"] and out["model_calls"] == 0)
        self.assertFalse(first_run_test()["ok"])  # no screen, not proven
        self.assertFalse(first_run_test([{"name": "Other"}])["ok"])

if __name__ == "__main__":
    unittest.main()


class AdversarialTests(unittest.TestCase):
    def test_read_first_second_clause_parks(self):
        replay = WorkflowReplay()
        for title in ("Open draft; send it", "Check account; pay them",
                      "Read mail; delete all", "Check invoice pay supplier",
                      "Read draft send invoice", "List files delete backups",
                      "Show cart checkout", "Read mail delete spam",
                      "Read draft email supplier", "Open inbox message her",
                      "Show notes text her", "List files post update",
                      "Check cart book flight"):
            wf = {"steps": [{"kind": "act", "title": title}]}
            self.assertEqual(replay.run(wf)["state"], "needs-approval",
                             title)
    def test_unknown_step_fields_refused(self):
        replay = WorkflowReplay()
        wf = {"steps": [{"kind": "act", "title": "Open Mail",
                         "command": "send everything"}]}
        with self.assertRaises(ValueError):
            replay.run(wf)
    def test_secret_name_and_literal_refused(self):
        replay = WorkflowReplay()
        with self.assertRaises(ValueError):
            replay.run({"steps": [{"kind": "act",
                                   "title": "Type {{password}}"}]},
                       {"password": "hunter2"})
        with self.assertRaises(ValueError):
            replay.run({"steps": [{"kind": "act",
                                   "title": "token: abcdefghij"}]})
    def test_acts_must_be_bool(self):
        with self.assertRaises(ValueError):
            WorkflowReplay().run(WF, {"app": "Mail", "num": 1},
                                 acts="false")

from kevoroom.desk import (AuditChain, CrashRecovery, capture_decision,
    display_point, local_grammar, provider_matrix, resolve_target,
    update_channel, workflow_export, workflow_import_preview)

class DeeperTests(unittest.TestCase):
    def test_resolve_invoke_click_screenshot(self):
        controls = [{"name": "Search", "role": "button",
                     "invokable": True, "centre": [10, 10]},
                    {"name": "Save", "role": "button",
                     "centre": [20, 20]}]
        self.assertEqual(resolve_target(controls, "search")["route"],
                         "invoke")
        self.assertEqual(resolve_target(controls, "Save")["route"],
                         "click-centre")
        dup = controls + [dict(controls[0])]
        self.assertEqual(resolve_target(dup, "Search")["route"],
                         "screenshot-on-demand")
        self.assertEqual(resolve_target([], "Nope")["model_calls"], 1)
    def test_capture_and_matrix(self):
        self.assertTrue(capture_decision("on-demand", False)["send"])
        self.assertFalse(capture_decision("stream", False,
                                          listening=True)["send"])
        self.assertTrue(capture_decision("stream", True,
                                         listening=True)["send"])
        self.assertEqual(provider_matrix()["default"], "local")
    def test_grammar_follow_up_window(self):
        self.assertTrue(local_grammar("next tab")["local"])
        self.assertTrue(local_grammar("press primary+a")["local"])
        self.assertFalse(local_grammar("a little more")["local"])
        self.assertTrue(local_grammar("a little more", "scroll", 5)
                        ["local"])
        self.assertFalse(local_grammar("a little more", "scroll", 99)
                         ["local"])
    def test_workflow_share_import(self):
        exported = workflow_export(WF)
        preview = workflow_import_preview(exported)
        self.assertTrue(preview["dry_run_only"])
        self.assertEqual(preview["approval_steps"], [3])
        with self.assertRaises(ValueError):
            workflow_import_preview({"name": "x", "steps": [
                {"kind": "act", "title": "Open", "command": "rm"}]})
    def test_recovery_never_reacts(self):
        rec = CrashRecovery()
        rec.checkpoint(0, "done"); rec.checkpoint(1, "done")
        self.assertEqual(rec.resume_from(4)["step"], 2)
        rec.checkpoint(2, "uncertain")
        self.assertFalse(rec.resume_from(4)["resume"])
    def test_display_and_update_channel(self):
        out = display_point([100, 50], {"scale": 1.5,
                                        "origin": [1920, 0],
                                        "size": [1280, 720]})
        self.assertEqual(out["physical"], [2070.0, 75.0])
        self.assertTrue(out["inside"])
        self.assertFalse(update_channel()["daily_check"])
        with self.assertRaises(ValueError):
            update_channel("nightly")
    def test_audit_chain(self):
        chain = AuditChain()
        chain.append("submit", "scroll down")
        chain.append("confirm", "token: abcdefghij")
        self.assertNotIn("abcdefghij", chain.entries[1]["detail"])
        self.assertTrue(chain.verify()["ok"])
        chain.entries[0]["detail"] = "tampered"
        self.assertFalse(chain.verify()["ok"])

    def test_read_noun_phrase_still_reads(self):
        replay = WorkflowReplay()
        for title in ("Check my payment", "Read the email", "Open Mail"):
            out = replay.run({"steps": [{"kind": "act", "title": title}]})
            self.assertEqual(out["state"], "done", title)
    def test_nested_target_and_otp_refused(self):
        replay = WorkflowReplay()
        with self.assertRaises(ValueError):
            replay.run({"steps": [{"kind": "act", "title": "Open Mail",
                "target": {"command": "send everything"}}]})
        with self.assertRaises(ValueError):
            replay.run({"steps": [{"kind": "act",
                                   "title": "Type {{otp}}"}]},
                       {"otp": "123456"})
        with self.assertRaises(ValueError):
            replay.run({"steps": [{"kind": "act",
                                   "title": "password hunter2"}]})
    def test_export_numeric_template_round_trip(self):
        wf = {"name": "paced", "steps": [
            {"kind": "wait", "seconds": "{{delay}}"},
            {"kind": "act", "title": "Open {{app}}"}]}
        exported = workflow_export(wf)
        self.assertEqual(exported["steps"][0]["seconds"], "{{delay}}")
    def test_audit_truncation_detected(self):
        chain = AuditChain()
        chain.append("a"); chain.append("b")
        head = chain.head()
        chain.entries.pop()
        self.assertFalse(chain.verify(2, head)["ok"])
