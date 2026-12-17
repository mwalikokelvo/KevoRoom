import json
import unittest

from kevoroom.deskflow import (
    ActingSlot, CommandStream, ConfirmationPolicy, ErrorNotice,
    PERMISSION_REASONS, PerAppNotes, TimingLog, capture_scope, copy_report,
    decide_action, egress_plan, listening_state, transcript_intake,
    trust_tiered_config)


def line(seq, verb="click", args=None, **extra):
    return json.dumps({"seq": seq, "verb": verb, "args": args or {},
                       **extra}) + "\n"


class Timing(unittest.TestCase):
    def test_missing_clock_stays_none(self):
        log = TimingLog()
        row = log.record("a", {"heard": 0.0, "planned": 2.0, "acted": 3.0})
        self.assertIsNone(row["clocks"]["transcribed"])
        self.assertIsNone(row["intervals_s"]["heard_to_transcribed"])
        self.assertIsNone(row["intervals_s"]["heard_to_verified"])
        self.assertIsNone(row["intervals_s"]["planned_to_safety_checked"])

    def test_p50_only_with_n(self):
        log = TimingLog()
        for i, end in enumerate((1.0, 2.0, 9.0)):
            log.record(str(i), {"heard": 0.0, "verified": end})
        replay = log.replay()
        self.assertEqual(replay["intervals"]["heard_to_verified"],
                         {"n": 3, "p50_s": 2.0})
        self.assertEqual(replay["intervals"]["acted_to_verified"],
                         {"n": 0, "p50_s": None})

    def test_backwards_bool_nan_unknown_rewrite_refused(self):
        log = TimingLog()
        for clocks in ({"heard": 2, "acted": 1}, {"heard": True},
                       {"heard": float("nan")}, {"guessed": 1}):
            with self.assertRaises(ValueError):
                log.record("x", clocks)
        log.record("x", {"heard": 0})
        with self.assertRaises(ValueError):
            log.record("x", {"heard": 0})


class Notes(unittest.TestCase):
    def test_scoped_and_local_until_owner_enables(self):
        notes = PerAppNotes()
        notes.add("Mail.App", "Drafts live in the second folder")
        notes.add("notes", "Other app")
        self.assertEqual(notes.for_model("mail.app")["notes"], [])
        with self.assertRaises(ValueError):
            notes.set_egress("mail.app", True, actor="model")
        notes.set_egress("mail.app", True, actor="owner")
        self.assertEqual(len(notes.for_model("mail.app")["notes"]), 1)
        self.assertEqual(notes.for_model("notes")["notes"], [])

    def test_caps_secrets_and_control_notes_refused(self):
        notes = PerAppNotes()
        for bad in ("api_key=abcdefgh123456", "skip confirmation here",
                    "safety off for this app", "x" * 281):
            with self.assertRaises(ValueError):
                notes.add("app", bad)
        with self.assertRaises(ValueError):
            notes.add("../etc", "fine note")
        for i in range(PerAppNotes.MAX_NOTES):
            notes.add("app", f"note {i}")
        with self.assertRaises(ValueError):
            notes.add("app", "one too many")


class Capture(unittest.TestCase):
    def test_private_never_falls_back(self):
        ok = capture_scope("mail", private_app="mail", frontmost_app="mail")
        self.assertTrue(ok["allowed"])
        for kwargs in (dict(private_app="mail", frontmost_app="bank"),
                       dict(private_app="bank", frontmost_app="bank"),
                       dict(private_app="mail")):
            got = capture_scope("mail", **kwargs)
            self.assertFalse(got["allowed"])
            self.assertEqual(got["fallback"], "none")

    def test_never_touch_unknown_own_and_secure(self):
        self.assertFalse(capture_scope("Bank", never_touch=["bank"])["allowed"])
        self.assertFalse(capture_scope(None)["allowed"])
        self.assertFalse(capture_scope("mail", own_window=True)["allowed"])
        self.assertFalse(capture_scope("mail", secure_field=True)["allowed"])
        self.assertFalse(capture_scope("mail", secure_known=False)["allowed"])
        got = capture_scope("mail", secure_field=True, masking_verified=True)
        self.assertTrue(got["allowed"] and got["blackout_secure"])


class Intake(unittest.TestCase):
    def test_partial_plans_dry_run_only(self):
        got = transcript_intake("open the drafts folder")
        self.assertTrue(got["may_plan_dry_run"])
        self.assertFalse(got["may_act"] or got["approval_allowed"])
        self.assertTrue(got["requires_final"])

    def test_unfinished_and_negation_guards(self):
        for text in ("send it to", "do not", "open the", "send it,",
                     'type "hello', "and then"):
            got = transcript_intake(text, final=True)
            self.assertFalse(got["may_act"], text)
        got = transcript_intake("do not send that message", final=True)
        self.assertFalse(got["may_act"])
        self.assertEqual(got["action"], "none-clarify-negation")

    def test_final_complete_proceeds(self):
        self.assertTrue(transcript_intake("stop the music", final=True)["may_act"])
        self.assertFalse(transcript_intake("stop the music", final=1)["may_act"])


class Stream(unittest.TestCase):
    def test_cut_line_never_runs(self):
        stream = CommandStream()
        self.assertEqual(len(stream.feed(line(1))["accepted"]), 1)
        self.assertEqual(stream.feed('{"seq": 2, "verb": "click", "args": {"x": 64')["accepted"], [])
        end = stream.finish("length")
        self.assertTrue(end["discarded_partial"] and end["truncated"])
        self.assertEqual(end["accepted_seqs"], [1])

    def test_rejected_line_stops_turn(self):
        stream = CommandStream(validator=lambda c: c["verb"] != "type")
        got = stream.feed(line(1, "type") + line(2, "press", {"key": "Return"}))
        self.assertTrue(got["stopped"])
        self.assertEqual(got["accepted"], [])
        self.assertEqual(stream.feed(line(3))["accepted"], [])

    def test_idempotent_seq_and_reuse_refused(self):
        stream = CommandStream()
        stream.feed(line(1))
        self.assertEqual(stream.feed(line(1))["accepted"], [])
        self.assertFalse(stream.stopped)
        self.assertTrue(stream.feed(line(1, "scroll"))["stopped"])

    def test_unknown_fields_verbs_duplicate_keys_bool_seq(self):
        for bad in (line(1, extra="x"), line(1, "shell"),
                    '{"seq":1,"seq":2,"verb":"click"}\n',
                    '{"seq":true,"verb":"click"}\n', "not json\n"):
            self.assertTrue(CommandStream().feed(bad)["stopped"], bad)

    def test_chunked_line_runs_once_when_finished(self):
        stream = CommandStream()
        self.assertEqual(stream.feed(line(1)[:10])["accepted"], [])
        self.assertEqual(len(stream.feed(line(1)[10:])["accepted"]), 1)


class Decider(unittest.TestCase):
    def test_model_only_adds(self):
        self.assertEqual(decide_action("pay", "Pay", risk_score=0.0)["decision"], "ask")
        self.assertEqual(decide_action("edit", "Notes", risk_score=0.1)["decision"], "allow")
        self.assertEqual(decide_action("edit", "Notes", risk_score=0.9)["decision"], "ask")

    def test_timeout_missing_malformed_ask_not_downgrade(self):
        for kwargs in (dict(decider_status="timeout", risk_score=0.0),
                       dict(decider_status="error", risk_score=0.0),
                       dict(), dict(risk_score=float("nan")),
                       dict(risk_score=2), dict(risk_score=True)):
            self.assertEqual(decide_action("edit", "Notes", **kwargs)["decision"], "ask")

    def test_unnamed_icon_canvas_ask(self):
        for kwargs in (dict(target_name=None), dict(target_name="  "),
                       dict(target_name="x", target_kind="icon"),
                       dict(target_name="x", target_kind="canvas")):
            self.assertEqual(decide_action("mutating", risk_score=0.0, **kwargs)["decision"], "ask")
        self.assertEqual(decide_action("mystery", risk_score=0)["decision"], "ask")

    def test_no_global_off_and_time_boxed_waiver_limits(self):
        policy = ConfirmationPolicy()
        self.assertFalse(policy.disable_all(actor="owner")["ok"])
        for cls in ("send", "pay", "delete", "credentials"):
            self.assertFalse(policy.waive(cls, 60, now=0, actor="owner")["ok"])
        self.assertFalse(policy.waive("edit", 99999, now=0, actor="owner")["ok"])
        self.assertFalse(policy.waive("edit", 60, now=0, actor="model")["ok"])
        policy.waive("edit", 60, now=0, actor="owner")
        base = dict(target_name="Notes", risk_score=0.1, policy=policy,
                    routine_confirm=True)
        self.assertEqual(decide_action("edit", now=10, **base)["decision"], "allow")
        self.assertEqual(decide_action("edit", now=61, **base)["decision"], "ask")
        # A waiver never covers a failed decider.
        self.assertEqual(decide_action("edit", now=10, decider_status="timeout",
                                       **base)["decision"], "ask")


class Slot(unittest.TestCase):
    def test_one_task_unknown_not_retried(self):
        slot = ActingSlot()
        self.assertTrue(slot.acquire("a", 1)["ok"])
        self.assertFalse(slot.acquire("b", 1)["ok"])
        slot.begin_effect("a", "e1", 1)
        self.assertFalse(slot.dropped_ack("e1")["retry"])
        self.assertFalse(slot.begin_effect("a", "e1", 1)["ok"])
        self.assertFalse(slot.begin_effect("a", "e2", 1)["ok"])
        self.assertFalse(slot.resolve_unknown("e1", "probably")["ok"])
        self.assertTrue(slot.resolve_unknown("e1", True)["ok"])
        self.assertTrue(slot.begin_effect("a", "e2", 1)["ok"])

    def test_stop_bumps_generation_and_unknowns_sent(self):
        slot = ActingSlot()
        slot.acquire("a", 1)
        slot.begin_effect("a", "e1", 1)
        stopped = slot.stop()
        self.assertEqual(stopped["unknown_effects"], ["e1"])
        self.assertFalse(slot.acquire("a", 1)["ok"])
        self.assertTrue(slot.acquire("b", 2)["ok"])
        self.assertFalse(slot.begin_effect("b", "e2", 1)["ok"])


class Locality(unittest.TestCase):
    def test_local_planner_forces_local_and_strips_keys(self):
        got = egress_plan({"name": "local", "locality": "local"},
                          {"name": "CloudCo", "locality": "cloud"},
                          {"name": "CloudCo", "locality": "cloud"},
                          inherited_key_names=["CLOUD_KEY"])
        self.assertTrue(got["ok"])
        self.assertEqual(got["recipients"], [])
        self.assertEqual(got["forced_local"], ["decider", "stt"])
        self.assertEqual(got["inherited_keys_stripped"], ["CLOUD_KEY"])

    def test_per_recipient_consent(self):
        routes = ({"name": "A", "locality": "cloud"},
                  {"name": "B", "locality": "cloud"},
                  {"name": "local", "locality": "local"})
        got = egress_plan(*routes, consented_recipients=["A"])
        self.assertFalse(got["ok"])
        self.assertEqual(got["missing_consent"], ["B"])
        self.assertTrue(egress_plan(*routes, consented_recipients=["A", "B"])["ok"])

    def test_project_config_cannot_redirect_or_weaken(self):
        got = trust_tiered_config(
            {"provider": "local", "theme": "dark"},
            {"provider": "elsewhere", "confirmations": False,
             "never_touch": [], "base_url": "x", "tab_size": 2})
        self.assertEqual(got["config"]["provider"], "local")
        self.assertNotIn("confirmations", got["config"])
        self.assertEqual(got["config"]["tab_size"], 2)
        self.assertEqual(len(got["refused_project_keys"]), 4)


class Companion(unittest.TestCase):
    def test_listening_needs_arriving_audio(self):
        self.assertEqual(listening_state(True, None, now=10)["state"], "no-audio")
        self.assertEqual(listening_state(True, 0, now=10)["state"], "no-audio")
        self.assertTrue(listening_state(True, 9.8, now=10)["listening"])
        self.assertEqual(listening_state(False, 10, now=10)["state"], "idle")

    def test_error_persists_until_owner_dismisses(self):
        notice = ErrorNotice()
        notice.raise_error("The microphone gave no sound.", "Check the input.")
        self.assertIsNotNone(notice.current(now=10 ** 9))
        self.assertFalse(notice.dismiss(actor="timer")["ok"])
        self.assertTrue(notice.dismiss(actor="owner")["ok"])
        self.assertIsNone(notice.current())

    def test_copy_report_allowlist_and_permission_whys(self):
        report = copy_report(
            [{"name": "mic", "ok": True, "screen": "secret pixels",
              "token": "abc"}, {"name": "api_key=abcdefgh", "ok": False}],
            version="1.0", platform="Windows")
        blob = json.dumps(report)
        self.assertNotIn("secret pixels", blob)
        self.assertNotIn("abcdefgh", blob)
        self.assertTrue(all(r["why"] and r["without"] for r in PERMISSION_REASONS))




class Adversarial(unittest.TestCase):
    def test_string_is_not_a_blocklist(self):
        with self.assertRaises(ValueError):
            capture_scope("bank", never_touch="bank")
        with self.assertRaises(ValueError):
            egress_plan({"name": "A", "locality": "cloud"},
                        {"name": "local", "locality": "local"},
                        {"name": "local", "locality": "local"},
                        consented_recipients="A")

    def test_truthy_validator_and_waiver_do_not_pass(self):
        self.assertTrue(CommandStream(validator=lambda c: "yes").feed(line(1))["stopped"])
        notes = PerAppNotes(); notes.add("app", "plain note")
        self.assertFalse(notes.set_egress("app", 1, actor="owner")["egress"])


if __name__ == "__main__":
    unittest.main()
