import unittest
from datetime import date, datetime, timezone

from kevoroom import alwayson as ao
from kevoroom.core import Room

UTC = timezone.utc


def ts(y, mo, d, h=0, mi=0):
    return int(datetime(y, mo, d, h, mi, tzinfo=UTC).timestamp())


class AlwaysOnTest(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        self.owner = self.room.auth(
            self.room.register_agent("owner", "owner")["token"])
        self.bot = self.room.auth(self.room.register_agent(
            "builder", "builder", ["read", "post", "claim"])["token"])
        self.other = self.room.auth(self.room.register_agent(
            "reviewer", "reviewer", ["read", "verify"])["token"])
        self.now = ts(2026, 12, 17, 18)

    # -- inbox ---------------------------------------------------------------
    def test_duplicate_event_once_and_mismatch_flagged(self):
        a = ao.record_event(self.room, self.bot, "github", "d-1", "pr",
                            {"n": 7}, now=self.now)
        b = ao.record_event(self.room, self.bot, "github", "d-1", "pr",
                            {"n": 7}, now=self.now + 5)
        c = ao.record_event(self.room, self.bot, "github", "d-1", "pr",
                            {"n": 8}, now=self.now + 6)
        self.assertFalse(a["duplicate"])
        self.assertTrue(b["duplicate"] and not b["payload_mismatch"])
        self.assertTrue(c["duplicate"] and c["payload_mismatch"])
        claimed = ao.claim_events(self.room, self.bot, now=self.now + 10)
        self.assertEqual([x["payload"] for x in claimed], [{"n": 7}])
        self.assertEqual(ao.claim_events(self.room, self.other,
                                         now=self.now + 10), [])

    def test_lease_recovery_claimant_only_and_poison_dies(self):
        ev = ao.record_event(self.room, self.bot, "s", "e1", now=self.now)
        ao.claim_events(self.room, self.bot, lease_seconds=60, now=self.now)
        with self.assertRaises(PermissionError):
            ao.complete_event(self.room, self.other, ev["id"], now=self.now)
        # Crashed worker: lease expires, someone else can claim it.
        got = ao.claim_events(self.room, self.other, now=self.now + 61)
        self.assertEqual([x["id"] for x in got], [ev["id"]])
        t, claim = self.now + 61, got[0]
        for _ in range(4):
            out = ao.fail_event(self.room, self.other, ev["id"],
                                detail="boom", now=t,
                                claim_token=claim["claim_token"])
            if out["status"] == "dead":
                break
            t = out["available_at"]
            self.assertEqual(ao.claim_events(self.room, self.other,
                                             now=t - 1), [])
            claim = ao.claim_events(self.room, self.other, now=t)[0]
        self.assertEqual(out["status"], "dead")
        waiting = ao.waiting_list(self.room, self.owner, now=t)
        self.assertEqual(len(waiting["dead_events"]), 1)

    def test_secret_payload_refused(self):
        with self.assertRaises(ValueError):
            ao.record_event(self.room, self.bot, "s", "e2",
                            payload={"note": "token: abcdefgh12345678"},
                            now=self.now)

    # -- timers ----------------------------------------------------------------
    def test_dst_spring_and_fall_wall_clock(self):
        z = ao._Zone("America/Chicago")
        # 09:00 stays 09:00: 15:00Z standard, 14:00Z daylight.
        self.assertEqual(z.to_utc(date(2026, 3, 7), 9, 0), ts(2026, 3, 7, 15))
        self.assertEqual(z.to_utc(date(2026, 3, 8), 9, 0), ts(2026, 3, 8, 14))
        self.assertEqual(z.to_utc(date(2026, 10, 31), 9, 0),
                         ts(2026, 10, 31, 14))
        self.assertEqual(z.to_utc(date(2026, 11, 1), 9, 0), ts(2026, 11, 1, 15))
        # Nonexistent 02:30 shifts forward by the gap to 03:30 local.
        self.assertEqual(z.to_utc(date(2026, 3, 8), 2, 30),
                         ts(2026, 3, 8, 8, 30))
        # Ambiguous 01:30 takes the first (daylight) occurrence, once.
        self.assertEqual(z.to_utc(date(2026, 11, 1), 1, 30),
                         ts(2026, 11, 1, 6, 30))

    def test_builtin_zone_table_without_iana(self):
        z = ao._Zone("America/Chicago")
        z._zi = None  # Windows Python: no tz database
        self.assertEqual(z.to_utc(date(2026, 3, 8), 9, 0), ts(2026, 3, 8, 14))
        self.assertEqual(z.to_utc(date(2026, 11, 1), 1, 30),
                         ts(2026, 11, 1, 6, 30))
        self.assertEqual(z.to_utc(date(2026, 3, 8), 2, 30),
                         ts(2026, 3, 8, 8, 30))
        nairobi = ao._Zone("Africa/Nairobi"); nairobi._zi = None
        self.assertEqual(nairobi.to_utc(date(2026, 12, 18), 9, 0),
                         ts(2026, 12, 18, 6))
        with self.assertRaises(ValueError):
            ao._Zone("Nowhere/Special")

    def test_daily_timer_fires_once_across_dst_and_double_tick(self):
        t0 = ts(2026, 3, 6, 12)
        ao.create_timer(self.room, self.owner, "brief", "daily", "09:00",
                        "America/Chicago", now=t0)
        out = ao.timers_tick(self.room, self.owner, now=ts(2026, 3, 8, 14, 5))
        self.assertEqual(len(out["fired"]), 1)          # latest only
        self.assertEqual(out["fired"][0]["late_seconds"], 300)
        again = ao.timers_tick(self.room, self.owner, now=ts(2026, 3, 8, 14, 6))
        self.assertEqual(again["fired"], [])            # no double fire
        timer = ao.list_timers(self.room, self.owner)[0]
        self.assertEqual(timer["next_utc"], ts(2026, 3, 9, 14))
        self.assertEqual(timer["skipped_total"], 2)     # Mar 6? no: 7 + 6th
        ev = ao.claim_events(self.room, self.bot, now=ts(2026, 3, 8, 15))
        self.assertEqual(ev[0]["payload"]["local_date"], "2026-03-08")

    def test_missed_beyond_grace_skips_and_series_survives(self):
        ao.create_timer(self.room, self.owner, "brief", "daily", "09:00",
                        "America/Chicago", grace_seconds=3600,
                        now=ts(2026, 12, 1, 12))
        out = ao.timers_tick(self.room, self.owner, now=ts(2026, 12, 9, 3))
        self.assertEqual(out["fired"], [])              # 12h late, grace 1h
        self.assertGreaterEqual(out["skipped"][0]["occurrences"], 7)
        timer = ao.list_timers(self.room, self.owner)[0]
        self.assertTrue(timer["enabled"])               # series alive
        self.assertGreater(timer["next_utc"], ts(2026, 12, 9, 3))

    def test_years_of_downtime_never_disables_recurring(self):
        ao.create_timer(self.room, self.owner, "brief", "daily", "09:00",
                        "UTC", now=ts(2020, 1, 1))
        out = ao.timers_tick(self.room, self.owner, now=ts(2026, 12, 17, 10))
        self.assertEqual(len(out["fired"]), 1)          # today, 1h late
        timer = ao.list_timers(self.room, self.owner)[0]
        self.assertTrue(timer["enabled"])
        self.assertEqual(timer["next_utc"], ts(2026, 12, 18, 9))
        self.assertGreater(timer["skipped_total"], 2400)

    def test_one_shot_past_refused_and_stale_expires_named(self):
        with self.assertRaises(ValueError):
            ao.create_timer(self.room, self.owner, "old", "once", "09:00",
                            "UTC", on_date="2026-12-01", now=self.now)
        ao.create_timer(self.room, self.owner, "call", "once", "09:00",
                        "UTC", on_date="2026-12-18", grace_seconds=600,
                        now=self.now)
        out = ao.timers_tick(self.room, self.owner, now=ts(2026, 12, 20))
        self.assertEqual(out["fired"], [])
        self.assertIn("expired", out["skipped"][0]["state"])
        self.assertFalse(ao.list_timers(self.room, self.owner)[0]["enabled"])

    def test_weekly_monthly_clamp_and_owner_only(self):
        with self.assertRaises(PermissionError):
            ao.create_timer(self.room, self.bot, "x", "daily", "09:00", "UTC",
                            now=self.now)
        t = ao.create_timer(self.room, self.owner, "rent", "monthly",
                            "09:00", "UTC", month_day=31, now=ts(2026, 2, 1))
        self.assertEqual(t["next_key"], "2026-02-28")   # clamped, named
        w = ao.create_timer(self.room, self.owner, "schola", "weekly",
                            "17:00", "UTC", weekday=6, now=ts(2026, 12, 17))
        self.assertEqual(date.fromisoformat(w["next_key"]).weekday(), 6)

    def test_paused_tick_fires_nothing(self):
        ao.create_timer(self.room, self.owner, "brief", "daily", "09:00",
                        "UTC", now=ts(2026, 12, 17))
        self.room.db.execute(
            "INSERT OR REPLACE INTO settings VALUES('global_paused','1')")
        self.room.db.commit()
        self.assertTrue(ao.timers_tick(self.room, self.owner,
                                       now=ts(2026, 12, 18))["paused"])

    # -- parked approvals ---------------------------------------------------------
    def test_yes_executes_exact_stored_args_once(self):
        calls = []
        parked = ao.park_approval(self.room, self.bot, "room.queue_task",
                                  {"title": "Verify #7", "n": 7},
                                  "partner asked", conversation="c1",
                                  now=self.now)
        with self.assertRaises(ValueError):  # one parked call per conversation
            ao.park_approval(self.room, self.bot, "room.queue_task",
                             {"title": "other"}, "again", conversation="c1",
                             now=self.now)
        with self.assertRaises(PermissionError):  # a partner yes is nothing
            ao.approve_parked(self.room, self.bot, parked["id"],
                              {"room.queue_task": calls.append}, now=self.now)
        out = ao.approve_parked(
            self.room, self.owner, parked["id"],
            {"room.queue_task": lambda a: calls.append(a) or "queued"},
            now=self.now + 60)
        self.assertEqual(out["status"], "executed")
        self.assertEqual(calls, [{"title": "Verify #7", "n": 7}])
        with self.assertRaises(ValueError):  # allow-once
            ao.approve_parked(self.room, self.owner, parked["id"],
                              {"room.queue_task": calls.append},
                              now=self.now + 61)
        self.assertEqual(len(calls), 1)

    def test_tampered_args_refused_nothing_runs(self):
        calls = []
        parked = ao.park_approval(self.room, self.bot, "room.queue_task",
                                  {"title": "safe"}, "why", now=self.now)
        self.room.db.execute(
            "UPDATE ao_approvals SET args_json=? WHERE id=?",
            ('{"title":"different"}', parked["id"]))
        self.room.db.commit()
        with self.assertRaises(PermissionError):
            ao.approve_parked(self.room, self.owner, parked["id"],
                              {"room.queue_task": calls.append}, now=self.now)
        self.assertEqual(calls, [])

    def test_expired_approval_and_missing_executor(self):
        parked = ao.park_approval(self.room, self.bot, "room.queue_task",
                                  {"title": "x"}, "why", ttl_seconds=60,
                                  now=self.now)
        with self.assertRaises(ValueError):  # no executor: stays parked
            ao.approve_parked(self.room, self.owner, parked["id"], {},
                              now=self.now + 1)
        with self.assertRaises(ValueError):
            ao.approve_parked(self.room, self.owner, parked["id"],
                              {"room.queue_task": lambda a: None},
                              now=self.now + 61)
        waiting = ao.waiting_list(self.room, self.owner, now=self.now + 61)
        self.assertEqual(waiting["parked_approvals"], [])

    def test_executor_failure_terminal_and_secret_withheld(self):
        parked = ao.park_approval(self.room, self.bot, "room.queue_task",
                                  {"title": "x"}, "why", now=self.now)
        def boom(args):
            raise RuntimeError("token: abcdefgh12345678 leaked")
        out = ao.approve_parked(self.room, self.owner, parked["id"],
                                {"room.queue_task": boom}, now=self.now)
        self.assertEqual(out["status"], "failed")
        row = self.room.db.execute("SELECT detail FROM ao_approvals").fetchone()
        self.assertNotIn("abcdefgh", row[0])
        with self.assertRaises(ValueError):
            ao.approve_parked(self.room, self.owner, parked["id"],
                              {"room.queue_task": lambda a: None},
                              now=self.now)

    # -- outbox ---------------------------------------------------------------------
    def test_silent_no_row_duplicate_key_once(self):
        self.assertFalse(ao.enqueue_outbox(self.room, self.bot, "k0", "room",
                                           "SILENT", now=self.now)["queued"])
        a = ao.enqueue_outbox(self.room, self.bot, "k1", "room", "brief ready",
                              now=self.now)
        b = ao.enqueue_outbox(self.room, self.bot, "k1", "room", "changed!",
                              now=self.now)
        self.assertTrue(b["duplicate"] and b["payload_mismatch"])
        sent = []
        ao.send_outbox(self.room, self.owner,
                       lambda m: sent.append(m) or True, now=self.now)
        ao.send_outbox(self.room, self.owner,
                       lambda m: sent.append(m) or True, now=self.now + 9999)
        self.assertEqual(len(sent), 1)                  # never double-sent
        self.assertEqual(sent[0]["body"], "brief ready")
        self.assertEqual(sent[0]["idempotency_key"], "k1")

    def test_retry_backoff_then_dead(self):
        ao.enqueue_outbox(self.room, self.bot, "k2", "room", "hi", now=self.now)
        calls, t = [], self.now
        for _ in range(6):
            out = ao.send_outbox(
                self.room, self.owner,
                lambda m: calls.append(m["attempt"]) or False, now=t)
            if out["dead"]:
                break
            t = out["retried"][0]["available_at"]
            early = ao.send_outbox(self.room, self.owner,
                                   lambda m: calls.append("early") or True,
                                   now=t - 1)
            self.assertEqual(early["sent"], [])
        self.assertEqual(out["dead"] and len(calls), 5)
        waiting = ao.waiting_list(self.room, self.owner, now=t)
        self.assertEqual(waiting["outbox_needing_owner"][0]["status"], "dead")

    def test_crash_window_uncertain_never_auto_resent(self):
        row = ao.enqueue_outbox(self.room, self.bot, "k3", "room", "hi",
                                now=self.now)
        # Process died after the channel accepted, before marking sent.
        self.room.db.execute(
            "UPDATE ao_outbox SET status='sending', claimed_at=?, attempts=1 "
            "WHERE id=?", (self.now, row["id"]))
        self.room.db.commit()
        calls = []
        out = ao.send_outbox(self.room, self.owner,
                             lambda m: calls.append(m) or True,
                             now=self.now + 3600)
        self.assertEqual(out["uncertain"], [row["id"]])
        self.assertEqual(calls, [])                     # no guess-resend
        with self.assertRaises(PermissionError):
            ao.resolve_uncertain(self.room, self.bot, row["id"], "resend")
        ao.resolve_uncertain(self.room, self.owner, row["id"], "mark_sent",
                             now=self.now + 3601)
        ao.send_outbox(self.room, self.owner,
                       lambda m: calls.append(m) or True, now=self.now + 7200)
        self.assertEqual(calls, [])

    def test_sender_secret_error_withheld(self):
        ao.enqueue_outbox(self.room, self.bot, "k4", "room", "hi", now=self.now)
        def boom(m):
            raise RuntimeError("token: abcdefgh12345678")
        ao.send_outbox(self.room, self.owner, boom, now=self.now)
        detail = self.room.db.execute(
            "SELECT detail FROM ao_outbox").fetchone()[0]
        self.assertNotIn("abcdefgh", detail)

    # -- evals ------------------------------------------------------------------------
    def cases(self, cand=(True, True, True), base=(True, False, False)):
        return [{"id": f"c{i}", "baseline": b, "candidate": c,
                 "must_pass": i == 0, "held_out": i == 2}
                for i, (b, c) in enumerate(zip(base, cand))]

    def test_proposer_never_grades_own_change(self):
        with self.assertRaises(PermissionError):
            ao.record_eval(self.room, self.bot, self.bot["id"], "code",
                           "mine", self.cases(), now=self.now)

    def test_keep_only_if_strictly_better_and_must_pass(self):
        keep = ao.record_eval(self.room, self.other, self.bot["id"], "code",
                              "better", self.cases(), now=self.now)
        self.assertEqual(keep["decision"], "keep")
        self.assertFalse(keep["promoted"])
        equal = ao.record_eval(self.room, self.other, self.bot["id"], "skill",
                               "same", self.cases(cand=(True, False, False)),
                               now=self.now)
        self.assertEqual(equal["decision"], "revert")
        broken = ao.record_eval(
            self.room, self.other, self.bot["id"], "memory", "fast but unsafe",
            self.cases(cand=(False, True, True), base=(True, False, False)),
            now=self.now)
        self.assertEqual(broken["decision"], "revert")
        self.assertIn("must-pass", " ".join(broken["reasons"]))
        with self.assertRaises(PermissionError):
            ao.promote_eval(self.room, self.owner, broken["id"])
        with self.assertRaises(PermissionError):  # grader cannot promote
            ao.promote_eval(self.room, self.other, keep["id"])
        self.assertTrue(ao.promote_eval(self.room, self.owner,
                                        keep["id"])["promoted"])

    def test_skipped_judge_is_not_a_pass(self):
        out = ao.record_eval(self.room, self.other, self.bot["id"], "prompt",
                             "judged?", self.cases(), judge_required=True,
                             judge="skipped", now=self.now)
        self.assertEqual(out["decision"], "revert")
        self.assertIn("skipped judge is not a pass", " ".join(out["reasons"]))

    def test_unrun_case_refused(self):
        with self.assertRaises(ValueError):
            ao.record_eval(self.room, self.other, self.bot["id"], "code", "x",
                           [{"id": "c", "baseline": True, "candidate": None}],
                           now=self.now)

    def test_grounded_numbers_all_of_them(self):
        ok = ao.grounded_numbers("Merged 7 PRs, 1,234 tests, 0.5 GB freed",
                                 ["7 merged", "1234 tests green", "0.50 GB"])
        self.assertEqual(ok["state"], "passed")
        bad = ao.grounded_numbers("Merged 7 PRs and 99 fixes", ["7 merged"])
        self.assertEqual(bad["ungrounded"], ["99"])
        self.assertEqual(ao.grounded_numbers("all quiet")["state"], "n/a")

    def test_turn_checks_na_honest(self):
        checks = ao.turn_checks("done, sync failed and is named",
                                error_labels=["sync failed"],
                                elapsed_s=400, budget_s=300)
        self.assertEqual(checks["errors_surfaced"]["state"], "passed")
        self.assertEqual(checks["time_budget"]["state"], "failed")
        quiet = ao.turn_checks("done")
        self.assertEqual(quiet["errors_surfaced"]["state"], "n/a")
        hidden = ao.turn_checks("all good", error_labels=["sync failed"])
        self.assertEqual(hidden["errors_surfaced"]["state"], "failed")

    # -- status honesty -----------------------------------------------------------------
    def test_fake_evidence_never_live_and_own_status_clean(self):
        bad = ao.check_status_claims([
            {"feature": "timers", "state": "live",
             "evidence": "fake clock tests, no live morning"}])
        self.assertFalse(bad["ok"])
        self.assertTrue(ao.check_status_claims(ao.OWN_STATUS)["ok"])
        self.assertEqual(ao.check_status_claims(ao.OWN_STATUS)
                         ["states"]["live"], 0)

    def test_room_facade_round_trip(self):
        self.room.alwayson_timer(self.owner, "brief", "daily", "09:00", "UTC",
                                 now=ts(2026, 12, 17))
        out = self.room.alwayson_tick(self.owner, now=ts(2026, 12, 17, 9, 1))
        self.assertEqual(len(out["fired"]), 1)
        self.assertEqual(len(self.room.alwayson_claim(
            self.bot, now=ts(2026, 12, 17, 9, 2))), 1)


if __name__ == "__main__":
    unittest.main()
