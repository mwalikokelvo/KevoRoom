import copy
import json
import unittest

from kevoroom.desk import classify_step, sign_workflow
from kevoroom.procedure import (ProcedureReplay, SavingsMeter,
                                export_procedure, record_procedure,
                                step_sensitive, validate_procedure)

SIGNING = "owner-" + "test-signing-value"  # fixture, not a credential


def page(controls, text=""):
    return {"text": text,
            "controls": [{"name": c} if isinstance(c, str) else c
                         for c in controls]}


def release_procedure():
    return {
        "name": "Publish a release", "version": 1,
        "require_text": "All apps",
        "first_run_tokens": 18000, "first_run_calls": 9,
        "steps": [
            {"kind": "click", "name": "View app: {{app}}"},
            {"kind": "click", "name": "Production"},
            {"kind": "type", "field": "Release notes",
             "value": "{{notes}}"},
            {"kind": "click", "name": "Next"},
            {"kind": "click", "name": "Save and publish"},
            {"kind": "expect", "text": "In review",
             "alternatives": ["En cours d'examen"]},
        ]}


CONTROLS = ["View app: Snake Arena", "Production", "Release notes",
            "Next", "Save and publish"]


class Harness:
    """Executor + probe + mock model; the mock explodes if called
    when a test expects zero model calls."""

    def __init__(self, controls=CONTROLS, text="All apps In review",
                 repair=None):
        self.acted = []
        self.model_calls = []
        self.controls, self.text = controls, text
        self._repair = repair

    def executor(self, step):
        self.acted.append(dict(step))
        return True

    def probe(self):
        return page(self.controls, self.text)

    def repairer(self, context):
        self.model_calls.append(copy.deepcopy(context))
        if self._repair is None:
            raise AssertionError("model called on an unchanged page")
        return self._repair(context)

    def replay(self, with_repairer=True):
        return ProcedureReplay(
            executor=self.executor, probe=self.probe,
            repairer=self.repairer if with_repairer else None,
            now=self._tick, sleep=lambda s: None)

    def _tick(self):
        self._clock = getattr(self, "_clock", 0) + 1
        return self._clock


def live(replay, procedure, variables):
    return replay.run(procedure, variables, acts=True, secret=SIGNING,
                      signature=sign_workflow(procedure, SIGNING, variables))


VARS = {"app": "Snake Arena", "notes": "Bug fixes"}


class ZeroCallReplay(unittest.TestCase):
    def test_unchanged_page_replays_with_zero_model_calls(self):
        h = Harness()  # repairer raises if touched
        r = h.replay()
        out = live(r, release_procedure(), VARS)
        self.assertEqual(out["state"], "needs-approval")  # publish
        out = r.approve_pending(True)
        self.assertEqual(out["state"], "done")
        self.assertEqual(out["meter"]["model_calls"], 0)
        self.assertEqual(h.model_calls, [])
        self.assertEqual(out["meter"]["tokens_spent"], 0)
        self.assertEqual(out["meter"]["tokens_saved"], 18000)
        self.assertEqual([a["kind"] for a in h.acted],
                         ["click", "click", "type", "click", "click"])
        self.assertEqual(h.acted[2]["value"], "Bug fixes")
        # The run log never carries typed values.
        self.assertNotIn("Bug fixes", json.dumps(out["steps"]))

    def test_new_values_and_alternative_labels_still_zero_calls(self):
        proc = release_procedure()
        proc["steps"][3]["alternatives"] = ["Suivant"]
        controls = [c if c != "Next" else "Suivant" for c in CONTROLS]
        h = Harness(controls)
        r = h.replay()
        out = live(r, proc, {"app": "Snake Arena", "notes": "v2 notes"})
        out = r.approve_pending(True)
        self.assertEqual(out["state"], "done")
        self.assertEqual(out["meter"]["model_calls"], 0)
        self.assertEqual(h.acted[3]["name"], "Suivant")

    def test_dry_run_is_default_and_acts_on_nothing(self):
        h = Harness()
        out = h.replay().run(release_procedure(), VARS)
        self.assertEqual(out["state"], "needs-approval")
        self.assertEqual(h.acted, [])
        self.assertEqual(out["meter"]["model_calls"], 0)

    def test_live_needs_signature_executor_and_probe(self):
        h = Harness()
        proc = release_procedure()
        with self.assertRaises(ValueError):
            h.replay().run(proc, VARS, acts=True)
        with self.assertRaises(ValueError):  # signature for other vars
            h.replay().run(proc, VARS, acts=True, secret=SIGNING,
                           signature=sign_workflow(
                               proc, SIGNING, {"app": "X", "notes": "Y"}))
        with self.assertRaises(ValueError):
            ProcedureReplay().run(
                proc, VARS, acts=True, secret=SIGNING,
                signature=sign_workflow(proc, SIGNING, VARS))


class ApprovalAlways(unittest.TestCase):
    def test_submit_send_pay_and_friends_park(self):
        for label in ("Submit", "Submit form", "Send", "Send changes "
                      "for review", "Pay now", "Place order",
                      "Complete purchase", "Confirm", "Delete app",
                      "Save and publish", "Share", "Enviar", "Payer",
                      "I agree", "Apply changes"):
            self.assertTrue(step_sensitive(
                {"kind": "click", "name": label, "alternatives": []}),
                label)
        self.assertEqual(classify_step("submit the form"), "approval")

    def test_benign_and_typing_do_not_park(self):
        for label in ("Next", "Production", "Back", "View app"):
            self.assertIsNone(step_sensitive(
                {"kind": "click", "name": label, "alternatives": []}))
        # Typing into an Email/Message field is not sending.
        for field in ("Email address", "Message", "Release notes"):
            self.assertIsNone(step_sensitive(
                {"kind": "type", "field": field, "value": "pay invoice",
                 "alternatives": []}))

    def test_flag_adds_but_never_removes_caution(self):
        self.assertTrue(step_sensitive(
            {"kind": "click", "name": "Continue", "sensitive": True,
             "alternatives": []}))
        self.assertTrue(step_sensitive(
            {"kind": "click", "name": "Submit", "sensitive": False,
             "alternatives": []}))

    def test_variable_cannot_smuggle_a_submit_label(self):
        proc = {"name": "P", "steps": [
            {"kind": "click", "name": "{{button}}"}]}
        h = Harness(["Submit"], text="")
        out = h.replay().run(proc, {"button": "Submit"})
        self.assertEqual(out["state"], "needs-approval")
        self.assertEqual(h.acted, [])

    def test_approval_every_run_and_rejection_acts_on_nothing(self):
        for _ in range(2):  # a demonstration is not standing approval
            h = Harness()
            r = h.replay()
            out = live(r, release_procedure(), VARS)
            self.assertEqual(out["state"], "needs-approval")
            self.assertEqual(out["pending"]["index"], 4)
            self.assertNotIn("Save and publish",
                             [a.get("name") for a in h.acted])
            out = r.approve_pending(False)
            self.assertEqual(out["state"], "rejected")
            self.assertNotIn("Save and publish",
                             [a.get("name") for a in h.acted])

    def test_earlier_steps_never_rerun_after_approval(self):
        h = Harness()
        r = h.replay()
        live(r, release_procedure(), VARS)
        r.approve_pending(True)
        self.assertEqual(len(h.acted), 5)


class DriftAndRepair(unittest.TestCase):
    def test_renamed_button_one_call_proposal_then_owner_accepts(self):
        controls = [c if c != "Next" else "Review release"
                    for c in CONTROLS]
        h = Harness(controls, repair=lambda ctx: {
            "name": "Review release", "tokens": 900})
        r = h.replay()
        out = live(r, release_procedure(), VARS)
        self.assertEqual(out["state"], "repair-proposed")
        self.assertEqual(out["pending"],
                         {"kind": "repair", "index": 3,
                          "proposal": "Review release"})
        self.assertEqual(out["meter"]["model_calls"], 1)
        # Only the changed step was asked about, with no run values.
        self.assertEqual(len(h.model_calls), 1)
        ctx = json.dumps(h.model_calls[0])
        self.assertIn("Next", ctx)
        self.assertNotIn("Bug fixes", ctx)
        self.assertNotIn("In review", ctx)  # no page text
        # Nothing acted on the proposal before the owner accepted.
        self.assertNotIn("Review release", [a.get("name") for a in h.acted])
        out = r.accept_repair(True)
        # "Review release" carries an approval verb, so the repaired
        # step parks too, then publishing parks again on its own.
        self.assertEqual(out["state"], "needs-approval")
        out = r.approve_pending(True)
        self.assertEqual(out["state"], "needs-approval")
        out = r.approve_pending(True)
        self.assertEqual(out["state"], "done")
        self.assertEqual(out["meter"]["model_calls"], 1)
        self.assertEqual(out["meter"]["tokens_spent"], 900)
        self.assertEqual(out["meter"]["tokens_saved"], 17100)
        updated = out["updated_procedure"]
        self.assertEqual(updated["version"], 2)
        self.assertEqual(updated["steps"][3]["name"], "Next")  # kept
        self.assertEqual(updated["steps"][3]["alternatives"],
                         ["Review release"])
        # The repaired version replays with zero calls, and the old
        # signature no longer authorises it live.
        h2 = Harness(controls)
        with self.assertRaises(ValueError):
            h2.replay().run(updated, VARS, acts=True, secret=SIGNING,
                            signature=sign_workflow(
                                release_procedure(), SIGNING, VARS))
        r2 = h2.replay()
        live(r2, updated, VARS)
        r2.approve_pending(True)  # Review release
        out2 = r2.approve_pending(True)  # Save and publish
        self.assertEqual(out2["state"], "done")
        self.assertEqual(out2["meter"]["model_calls"], 0)

    def test_repair_proposing_submit_still_needs_approval(self):
        proc = {"name": "P", "steps": [{"kind": "click", "name": "Next"}]}
        h = Harness(["Submit now"], text="",
                    repair=lambda ctx: {"name": "Submit now", "tokens": 5})
        r = h.replay()
        out = live(r, proc, {})
        self.assertEqual(out["state"], "repair-proposed")
        out = r.accept_repair(True)
        self.assertEqual(out["state"], "needs-approval")
        self.assertEqual(h.acted, [])

    def test_bad_proposals_fail_closed(self):
        proc = {"name": "P", "steps": [{"kind": "click", "name": "Next"}]}
        for proposal in ("Not on page", "", None, {"name": "Password"}):
            h = Harness([{"name": "Password", "password": True}, "Other"],
                        text="", repair=lambda ctx, p=proposal: p)
            out = live(h.replay(), proc, {})
            self.assertEqual(out["state"], "repair-failed", proposal)
            self.assertEqual(h.acted, [])

    def test_rejected_repair_acts_on_nothing(self):
        proc = {"name": "P", "steps": [{"kind": "click", "name": "Next"}]}
        h = Harness(["Continue"], text="",
                    repair=lambda ctx: "Continue")
        r = h.replay()
        live(r, proc, {})
        self.assertEqual(r.accept_repair(False)["state"], "repair-rejected")
        self.assertEqual(h.acted, [])

    def test_ambiguous_disabled_and_missing_without_model(self):
        proc = {"name": "P", "steps": [{"kind": "click", "name": "Next"}]}
        cases = [(["Next", "Next"], "ambiguous"),
                 ([{"name": "Next", "disabled": True}], "disabled"),
                 (["Other"], "missing")]
        for controls, drift in cases:
            h = Harness(controls, text="",
                        repair=lambda ctx: "Other")
            out = live(h.replay(with_repairer=(drift != "missing")),
                       proc, {})
            self.assertEqual(out["state"], "drift", drift)
            self.assertEqual(out["steps"][0]["drift"], drift)
            self.assertEqual(out["meter"]["model_calls"], 0, drift)
            self.assertEqual(h.acted, [])

    def test_page_changed_and_expect_unmet_make_no_calls(self):
        h = Harness(CONTROLS, text="Sign in")
        out = live(h.replay(), release_procedure(), VARS)
        self.assertEqual(out["state"], "page-changed")
        self.assertEqual(h.acted, [])
        h = Harness(CONTROLS, text="All apps, something else")
        r = h.replay()
        live(r, release_procedure(), VARS)
        out = r.approve_pending(True)
        self.assertEqual(out["state"], "expect-unmet")
        self.assertEqual(out["meter"]["model_calls"], 0)
        self.assertIsNone(out["meter"]["tokens_saved"])  # not done

    def test_too_much_drift_stops_instead_of_replanning(self):
        steps = [{"kind": "click", "name": f"Old {i}"} for i in range(4)]
        proc = {"name": "P", "steps": steps}
        answers = iter(["New 0", "New 1", "New 2", "New 3"])
        h = Harness([f"New {i}" for i in range(4)], text="",
                    repair=lambda ctx: next(answers))
        r = h.replay()
        out = live(r, proc, {})
        for _ in range(2):
            self.assertEqual(out["state"], "repair-proposed")
            out = r.accept_repair(True)
        self.assertEqual(out["state"], "too-much-drift")
        self.assertEqual(out["meter"]["model_calls"], 2)

    def test_no_observation_fails_closed(self):
        proc = {"name": "P", "steps": [{"kind": "click", "name": "Next"}]}
        r = ProcedureReplay(executor=lambda s: True, probe=lambda: None)
        out = live(r, proc, {})
        self.assertEqual(out["state"], "no-observation")


class TeachRecording(unittest.TestCase):
    def test_secrets_excluded_values_never_stored(self):
        out = record_procedure("Check a bill", [
            {"type": "navigate",
             "url": "https://example.test/login?token=abc123&x=1#frag"},
            {"type": "type", "field": "Email address",
             "value": "person@example.test", "x": 10, "y": 20},
            {"type": "type", "field": "Password", "field_type": "password",
             "value": "hunter2hunter2"},
            {"type": "type", "field": "Code", "autocomplete": "one-time-code",
             "value": "123456"},
            {"type": "type", "field": "Card number",
             "value": "4111 1111 1111 1111"},
            {"type": "type", "field": "Notes",
             "value": "api_" + "key=" + "sk-" + "abcdefghijklmnop"},
            {"type": "click", "name": "Submit", "screenshot": "data:..."},
        ], expect_text="Welcome")
        blob = json.dumps(out)
        for leaked in ("hunter2", "123456", "4111", "sk-", "token=abc",
                       "person@example.test", "Password", "Card number",
                       "data:", "screenshot"):
            self.assertNotIn(leaked, blob, leaked)
        self.assertEqual(out["excluded_secret_fields"], 4)
        self.assertEqual(out["stored_typed_values"], 0)
        steps = out["procedure"]["steps"]
        self.assertEqual(steps[0]["url"], "https://example.test/login")
        self.assertEqual(steps[1]["value"], "{{email_address}}")
        self.assertEqual(steps[2]["kind"], "pause")  # one pause, not four
        self.assertEqual(steps[3]["name"], "Submit")

    def test_pause_then_user_resumes_and_submit_still_parks(self):
        proc = record_procedure("Sign in", [
            {"type": "type", "field": "Password",
             "field_type": "password", "value": "x" * 12},
            {"type": "click", "name": "Submit"},
        ])["procedure"]
        h = Harness(["Submit"], text="")
        r = h.replay()
        out = live(r, proc, {})
        self.assertEqual(out["state"], "paused-for-user")
        out = r.resume_after_pause()
        self.assertEqual(out["state"], "needs-approval")
        self.assertEqual(h.acted, [])

    def test_named_params_and_unknown_events(self):
        out = record_procedure("Notes", [
            {"type": "type", "field": "Release notes", "value": "Bug fixes"},
        ], params={"notes": "Bug fixes"})
        self.assertEqual(out["procedure"]["steps"][0]["value"], "{{notes}}")
        self.assertNotIn("Bug fixes", json.dumps(out))
        with self.assertRaises(ValueError):
            record_procedure("X", [{"type": "eval", "code": "1"}])
        with self.assertRaises(ValueError):
            record_procedure("X", [{"type": "navigate",
                                    "url": "javascript:alert(1)"}])
        with self.assertRaises(ValueError):
            record_procedure("X", [{"type": "navigate",
                                    "url": "https://u:p@example.test/"}])


class ValidationAndMeter(unittest.TestCase):
    def test_typed_literals_secret_fields_and_bad_shapes_refused(self):
        bad = [
            {"name": "P", "steps": [{"kind": "type", "field": "Notes",
                                     "value": "stored text"}]},
            {"name": "P", "steps": [{"kind": "type", "field": "Password",
                                     "value": "{{v}}"}]},
            {"name": "P", "steps": [{"kind": "type", "field": "{{f}}",
                                     "value": "{{v}}"}]},
            {"name": "P", "steps": [{"kind": "click", "name": "Next",
                                     "javascript": "x"}]},
            {"name": "P", "steps": [{"kind": "shell", "cmd": "x"}]},
            {"name": "P", "steps": []},
            {"name": "P", "steps": [{"kind": "open",
                                     "url": "file:///etc/passwd"}]},
            {"name": "P", "owner_key": "x",
             "steps": [{"kind": "click", "name": "Next"}]},
        ]
        for proc in bad:
            with self.assertRaises(ValueError, msg=json.dumps(proc)):
                validate_procedure(proc, {"v": "1", "f": "Password"})

    def test_secret_variables_and_missing_variables_refused(self):
        proc = {"name": "P", "steps": [
            {"kind": "type", "field": "Notes", "value": "{{notes}}"}]}
        with self.assertRaises(ValueError):
            validate_procedure(proc, {"notes": "token=abcdefghijklmnop"})
        with self.assertRaises(ValueError):
            validate_procedure(proc, {})
        with self.assertRaises(ValueError):
            validate_procedure(proc, {"notes": "ok", "api_key": "x"})

    def test_export_has_names_never_values(self):
        out = export_procedure(release_procedure())
        self.assertEqual(out["variables"], ["app", "notes"])
        self.assertFalse(out["signed"])
        self.assertNotIn("first_run_tokens", out)

    def test_meter_claims_savings_only_when_measured(self):
        meter = SavingsMeter()
        self.assertIsNone(meter.snapshot()["tokens_saved"])
        h = Harness()
        r = h.replay()
        live(r, release_procedure(), VARS)
        meter.record(r.approve_pending(True))
        proc = {"name": "P", "steps": [{"kind": "click", "name": "Next"}]}
        meter.record(Harness(["Next"], text="").replay().run(proc, {}))
        snap = meter.snapshot()
        self.assertEqual(snap["runs"], 2)
        self.assertEqual(snap["model_calls"], 0)
        self.assertEqual(snap["tokens_saved"], 18000)
        self.assertEqual(snap["measured_runs"], 1)

    def test_hidden_characters_and_card_numbers(self):
        self.assertTrue(step_sensitive(
            {"kind": "click", "name": "Sub\u200bmit", "alternatives": []}))
        self.assertTrue(step_sensitive(
            {"kind": "click", "name": "Complete submission",
             "alternatives": []}))
        proc = {"name": "P", "steps": [
            {"kind": "type", "field": "Notes", "value": "{{notes}}"}]}
        with self.assertRaises(ValueError):
            validate_procedure(proc, {"notes": "4111 1111 1111 1111"})
        out = record_procedure("X", [
            {"type": "type", "field": "Notes",
             "value": "4111 1111 1111 1111"}])
        self.assertEqual(out["excluded_secret_fields"], 1)
        self.assertNotIn("4111", json.dumps(out))

    def test_executor_failure_stops_without_leaking(self):
        def boom(step):
            raise RuntimeError("token=abcdefghijklmnop")
        proc = {"name": "P", "steps": [{"kind": "click", "name": "Next"},
                                        {"kind": "click", "name": "Next"}]}
        r = ProcedureReplay(executor=boom,
                            probe=lambda: page(["Next"]))
        out = live(r, proc, {})
        self.assertEqual(out["state"], "step-failed")
        self.assertEqual(len(out["steps"]), 1)
        self.assertNotIn("abcdefghij", json.dumps(out))


if __name__ == "__main__":
    unittest.main()
