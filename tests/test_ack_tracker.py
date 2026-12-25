import calendar
import unittest

from kevoroom.ack_tracker import next_run, parse_cron
from kevoroom.core import Room
from kevoroom.server import TOOLS, dispatch


def ts(y, m, d, h=0, mi=0):
    return calendar.timegm((y, m, d, h, mi, 0, 0, 0, 0))


class CronNextRunTest(unittest.TestCase):
    def test_daily_chicago_winter_and_summer_offsets(self):
        winter = next_run("6 8 * * *", "America/Chicago",
                          after=ts(2026, 12, 25, 22, 41))
        self.assertEqual(winter["local"], "2026-12-26T08:06:00-06:00")
        self.assertEqual(winter["utc"], "2026-12-26T14:06:00Z")
        self.assertFalse(winter["shifted_gap"])
        summer = next_run("6 8 * * *", "America/Chicago",
                          after=ts(2026, 7, 1, 20, 0))
        self.assertEqual(summer["local"], "2026-07-02T08:06:00-05:00")
        self.assertEqual(summer["utc"], "2026-07-02T13:06:00Z")

    def test_strictly_after(self):
        exact = ts(2026, 12, 26, 14, 6)
        nxt = next_run("6 8 * * *", "America/Chicago", after=exact)
        self.assertEqual(nxt["local"], "2026-12-27T08:06:00-06:00")

    def test_spring_forward_gap_shifts_and_flags(self):
        # 2026-03-08 02:30 does not exist in Chicago; shifts to 03:30 CDT.
        nxt = next_run("30 2 * * *", "America/Chicago",
                       after=ts(2026, 3, 8, 6, 0))
        self.assertEqual(nxt["local"], "2026-03-08T03:30:00-05:00")
        self.assertEqual(nxt["utc"], "2026-03-08T08:30:00Z")
        self.assertTrue(nxt["shifted_gap"])
        # The next day is a plain 02:30 CDT again.
        nxt = next_run("30 2 * * *", "America/Chicago", after=nxt["epoch"])
        self.assertEqual(nxt["local"], "2026-03-09T02:30:00-05:00")
        self.assertFalse(nxt["shifted_gap"])

    def test_spring_forward_wall_time_stays_wall_time(self):
        before = next_run("0 9 * * *", "America/Chicago",
                          after=ts(2026, 3, 7, 16, 0))
        self.assertEqual(before["local"], "2026-03-08T09:00:00-05:00")
        self.assertEqual(before["utc"], "2026-03-08T14:00:00Z")

    def test_fall_back_ambiguous_fires_once_first_occurrence(self):
        # 2026-11-01 01:30 happens twice; first (CDT, -05:00) only.
        nxt = next_run("30 1 * * *", "America/Chicago",
                       after=ts(2026, 11, 1, 5, 0))
        self.assertEqual(nxt["local"], "2026-11-01T01:30:00-05:00")
        self.assertEqual(nxt["utc"], "2026-11-01T06:30:00Z")
        after = next_run("30 1 * * *", "America/Chicago",
                         after=nxt["epoch"])
        self.assertEqual(after["local"], "2026-11-02T01:30:00-06:00")

    def test_weekday_range_skips_weekend(self):
        # Fri 2026-12-25 16:41 CST -> Mon 2026-12-28 06:48 CST.
        nxt = next_run("48 6 * * 1-5", "America/Chicago",
                       after=ts(2026, 12, 25, 22, 41))
        self.assertEqual(nxt["local"], "2026-12-28T06:48:00-06:00")

    def test_dom_dow_or_semantics_and_names(self):
        # Both restricted: Monday OR the 1st, whichever comes first.
        nxt = next_run("0 9 1 * MON", "UTC", after=ts(2026, 12, 25))
        self.assertEqual(nxt["local"], "2026-12-28T09:00:00+00:00")
        nxt = next_run("0 9 1 JAN *", "UTC", after=ts(2026, 12, 25))
        self.assertEqual(nxt["local"], "2027-01-01T09:00:00+00:00")

    def test_steps_lists_and_sunday_seven(self):
        nxt = next_run("*/15 * * * *", "UTC", after=ts(2026, 12, 25, 10, 7))
        self.assertEqual(nxt["local"], "2026-12-25T10:15:00+00:00")
        nxt = next_run("0 12 * * 7", "UTC", after=ts(2026, 12, 25))
        self.assertEqual(nxt["local"], "2026-12-27T12:00:00+00:00")  # Sunday
        self.assertEqual(parse_cron("0,30 8-10/2 * * *")["hour"], {8, 10})

    def test_gap_tie_prefers_plain_wall_time(self):
        # 02:00 shifts to 03:00 CDT; a plain 03:00 fires at the same
        # epoch, so the fire is not flagged as a gap shift.
        nxt = next_run("0,30 2,3 * * *", "America/Chicago",
                       after=ts(2026, 3, 8, 6, 0))
        self.assertEqual(nxt["local"], "2026-03-08T03:00:00-05:00")
        self.assertFalse(nxt["shifted_gap"])

    def test_leap_day_and_never_fires(self):
        nxt = next_run("0 0 29 2 *", "UTC", after=ts(2027, 3, 1))
        self.assertEqual(nxt["local"], "2028-02-29T00:00:00+00:00")
        with self.assertRaises(ValueError):
            next_run("0 0 31 4 *", "UTC", after=ts(2026, 1, 1))

    def test_bad_cron_and_zone_refused(self):
        for bad in ("", "6 8 * *", "61 8 * * *", "6 25 * * *",
                    "6 8 * * 8", "6 8 * FOO *", "*/0 * * * *",
                    "6 8 5-2 * *"):
            with self.assertRaises(ValueError, msg=bad):
                parse_cron(bad)
        with self.assertRaises(ValueError):
            next_run("6 8 * * *", "Nowhere/Special", after=ts(2026, 1, 1))


class TrackerLedgerTest(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        self.owner_reg = self.room.register_agent("owner", "owner")
        self.owner = self.room.auth(self.owner_reg["token"])
        self.bot_reg = self.room.register_agent("builder", "builder",
                                                ["read"])
        self.bot = self.room.auth(self.bot_reg["token"])
        self.now = ts(2026, 12, 25, 22, 41)

    def test_empty_by_default(self):
        snap = self.room.tracker_snapshot(self.owner, now=self.now)
        self.assertEqual(snap["counts"],
                         {"briefs": 0, "acked": 0, "pending": 0, "stale": 0,
                          "routines": 0, "routines_enabled": 0,
                          "lessons_checked": 0, "lessons_verified": 0,
                          "lessons_needs_source_verification": 0,
                          "routines_model_verified": 0,
                          "routines_model_flagged": 0,
                          "completions_checked": 0,
                          "completions_receipted": 0,
                          "completions_failed_receipt": 0,
                          "scholar_checked": 0, "scholar_duty_done": 0,
                          "scholar_not_duty_done": 0,
                          "intake_checked": 0, "intake_healthy": 0,
                          "intake_flagged": 0,
                          "builder_checked": 0, "builder_healthy": 0,
                          "builder_flagged": 0,
                          "hr_checked": 0, "hr_healthy": 0,
                          "hr_flagged": 0,
                          "room_service_checked": 0,
                          "room_service_healthy": 0,
                          "room_service_flagged": 0,
                          "prefect_checked": 0, "prefect_healthy": 0,
                          "prefect_flagged": 0})
        self.assertEqual(snap["briefs"], [])
        self.assertEqual(snap["routines"], [])

    def test_brief_lifecycle_pending_stale_acked_resend(self):
        row = self.room.brief_add(self.owner, "bot-a", "Role brief", "v1",
                                  stale_after_hours=48, now=self.now)
        self.assertEqual(row["state"], "pending")
        later = self.now + 49 * 3600
        snap = self.room.tracker_snapshot(self.owner, now=later)
        self.assertEqual(snap["briefs"][0]["state"], "stale")
        self.assertEqual(snap["counts"]["stale"], 1)
        acked = self.room.brief_ack(self.owner, row["id"], "seen",
                                    now=later)
        self.assertEqual(acked["state"], "acked")
        # Idempotent: a second ack keeps the first ack time.
        again = self.room.brief_ack(self.owner, row["id"], "again",
                                    now=later + 3600)
        self.assertEqual(again["acked_at"], later)
        resent = self.room.brief_resend(self.owner, row["id"],
                                        now=later + 7200)
        self.assertEqual(resent["state"], "pending")
        self.assertEqual(resent["sends"], 2)
        self.assertEqual(resent["acked_at"], 0)

    def test_duplicate_brief_and_routine_refused(self):
        self.room.brief_add(self.owner, "bot-a", "Role brief", "v1",
                            now=self.now)
        with self.assertRaises(ValueError):
            self.room.brief_add(self.owner, "bot-a", "Role brief", "v1",
                                now=self.now)
        self.room.ack_routine_add(self.owner, "digest", "6 8 * * *",
                                  "America/Chicago", now=self.now)
        with self.assertRaises(ValueError):
            self.room.ack_routine_add(self.owner, "digest", "6 8 * * *",
                                      "America/Chicago", now=self.now)

    def test_routine_proof_and_enable_toggle(self):
        row = self.room.ack_routine_add(self.owner, "morning digest",
                                        "6 8 * * *", "America/Chicago",
                                        now=self.now)
        self.assertTrue(row["enabled"])
        self.assertEqual(row["next_run"]["local"],
                         "2026-12-26T08:06:00-06:00")
        off = self.room.ack_routine_set_enabled(
            self.owner, row["id"], False, now=self.now)
        self.assertFalse(off["enabled"])
        # Proof still computes while disabled; enabled is its own column.
        self.assertEqual(off["next_run"]["local"],
                         "2026-12-26T08:06:00-06:00")
        with self.assertRaises(ValueError):
            self.room.ack_routine_add(self.owner, "bad", "99 * * * *",
                                      "America/Chicago", now=self.now)

    def test_synthetic_seed_idempotent_and_clear_keeps_real(self):
        real = self.room.brief_add(self.owner, "real-bot", "Role brief",
                                   "v1", now=self.now)
        seeded = self.room.tracker_seed_synthetic(self.owner, now=self.now)
        self.assertEqual(seeded["added"], 33)
        self.assertEqual(seeded["counts"]["briefs"], 14)
        self.assertEqual(seeded["counts"]["acked"], 5)
        self.assertEqual(seeded["counts"]["pending"], 6)  # 5 seed + real
        self.assertEqual(seeded["counts"]["stale"], 3)
        self.assertEqual(seeded["counts"]["routines"], 3)
        bots = {b["bot"] for b in seeded["briefs"] if b["synthetic"]}
        self.assertEqual(len(bots), 13)
        again = self.room.tracker_seed_synthetic(self.owner, now=self.now)
        self.assertEqual(again["added"], 0)
        cleared = self.room.tracker_clear_synthetic(self.owner,
                                                    now=self.now)
        self.assertEqual(cleared["cleared_briefs"], 13)
        self.assertEqual(cleared["cleared_routines"], 3)
        self.assertEqual(cleared["cleared_lessons"], 2)
        self.assertEqual(cleared["cleared_completions"], 3)
        self.assertEqual(cleared["cleared_scholar"], 2)
        self.assertEqual(cleared["cleared_intake"], 2)
        self.assertEqual(cleared["cleared_builder"], 2)
        self.assertEqual(cleared["cleared_hr"], 2)
        self.assertEqual(cleared["cleared_room_service"], 2)
        self.assertEqual(cleared["cleared_prefect"], 2)
        self.assertEqual([b["id"] for b in cleared["briefs"]], [real["id"]])
        self.assertEqual(cleared["routines"], [])

    def test_receipt_digest_stable_then_changes_with_state(self):
        self.room.tracker_seed_synthetic(self.owner, now=self.now)
        first = self.room.tracker_receipt(self.owner, now=self.now)
        second = self.room.tracker_receipt(self.owner, now=self.now + 60)
        self.assertEqual(first["kind"], "kevoroom-ack-routine-proof")
        self.assertEqual(first["counts"]["briefs"], 13)
        self.assertEqual(first["digest_sha256"], second["digest_sha256"])
        pending = [b for b in first["briefs"] if b["state"] == "pending"][0]
        self.room.brief_ack(self.owner, pending["id"], now=self.now + 120)
        third = self.room.tracker_receipt(self.owner, now=self.now + 180)
        self.assertNotEqual(first["digest_sha256"], third["digest_sha256"])
        self.assertEqual(third["counts"]["acked"], 6)

    def test_owner_only_and_dispatch_surface(self):
        with self.assertRaises(PermissionError):
            self.room.tracker_snapshot(self.bot, now=self.now)
        with self.assertRaises(PermissionError):
            self.room.brief_add(self.bot, "bot-a", "Role brief",
                                now=self.now)
        for tool in ("tracker_snapshot", "brief_add", "brief_ack",
                     "brief_resend", "brief_delete", "ack_routine_add",
                     "ack_routine_set_enabled", "ack_routine_delete",
                     "lesson_check_add", "lesson_check_delete",
                     "completion_check_add", "completion_check_delete",
                     "scholar_check_add", "scholar_check_delete",
                     "intake_check_add", "intake_check_delete",
                     "builder_check_add", "builder_check_delete",
                     "hr_check_add", "hr_check_delete",
                     "room_service_check_add",
                     "room_service_check_delete",
                     "prefect_check_add", "prefect_check_delete",
                     "tracker_seed_synthetic", "tracker_clear_synthetic",
                     "tracker_receipt"):
            self.assertIn(tool, TOOLS)
        out = dispatch(self.room, self.owner_reg["token"],
                       "tracker_seed_synthetic", {})
        self.assertEqual(out["counts"]["briefs"], 13)
        receipt = dispatch(self.room, self.owner_reg["token"],
                           "tracker_receipt", {})
        self.assertEqual(len(receipt["digest_sha256"]), 64)

    def test_snapshot_survives_uncomputable_routine(self):
        # Stored in a leap stretch, read years later: the row names
        # its failure instead of taking the snapshot down.
        self.room.ack_routine_add(self.owner, "leap", "0 0 29 2 *", "UTC",
                                  now=ts(2027, 3, 1))
        snap = self.room.tracker_snapshot(self.owner, now=ts(2028, 3, 1))
        self.assertIsNone(snap["routines"][0]["next_run"])
        self.assertIn("never fires", snap["routines"][0]["next_run_error"])
        receipt = self.room.tracker_receipt(self.owner, now=ts(2028, 3, 1))
        self.assertEqual(len(receipt["digest_sha256"]), 64)

    def test_lesson_gate_verdict_matrix(self):
        # The flawed-gloss shape: no source check, no drill, no recall.
        bad = self.room.lesson_check_add(
            self.owner, "bot-es", "Gloss check", "none", False, False,
            "Flawed gloss: 'Te quedó' as 'your turn' (te toca = your "
            "turn; te queda = you have left)", now=self.now)
        self.assertEqual(bad["verdict"], "needs-source-verification")
        self.assertEqual(bad["missing"],
                         ["source-verification (RAE/Cervantes)",
                          "retrieval drill", "yesterday recall"])
        # Source alone is not enough; gaps are named exactly.
        partial = self.room.lesson_check_add(
            self.owner, "bot-es", "Sourced only", "RAE", False, True,
            now=self.now)
        self.assertEqual(partial["verdict"], "needs-source-verification")
        self.assertEqual(partial["missing"], ["retrieval drill"])
        # An untrusted source never verifies, even with drill+recall.
        blog = self.room.lesson_check_add(
            self.owner, "bot-es", "Blog sourced", "some blog", True, True,
            now=self.now)
        self.assertEqual(blog["verdict"], "needs-source-verification")
        self.assertEqual(blog["missing"],
                         ["source-verification (RAE/Cervantes)"])
        # Trusted source (either spelling) + drill + recall verifies.
        for source in ("RAE", "Cervantes", "Instituto Cervantes", " rae "):
            ok = self.room.lesson_check_add(
                self.owner, "bot-es", f"Verified {source}", source,
                True, True, now=self.now)
            self.assertEqual(ok["verdict"], "verified", source)
            self.assertEqual(ok["missing"], [])

    def test_lesson_gate_in_receipt_and_seed(self):
        seeded = self.room.tracker_seed_synthetic(self.owner, now=self.now)
        self.assertEqual(seeded["counts"]["lessons_checked"], 2)
        self.assertEqual(seeded["counts"]["lessons_verified"], 1)
        self.assertEqual(
            seeded["counts"]["lessons_needs_source_verification"], 1)
        flawed = [l for l in seeded["lesson_checks"]
                  if l["verdict"] == "needs-source-verification"][0]
        self.assertIn("Te quedó", flawed["note"])
        self.assertIn("te toca = your turn", flawed["note"])
        receipt = self.room.tracker_receipt(self.owner, now=self.now)
        self.assertEqual(len(receipt["lesson_checks"]), 2)
        # A new flagged lesson moves the digest.
        self.room.lesson_check_add(self.owner, "bot-es", "New lesson",
                                   "none", now=self.now)
        moved = self.room.tracker_receipt(self.owner, now=self.now)
        self.assertNotEqual(receipt["digest_sha256"],
                            moved["digest_sha256"])
        self.assertEqual(
            moved["counts"]["lessons_needs_source_verification"], 2)
        with self.assertRaises(PermissionError):
            self.room.lesson_check_add(self.bot, "bot-es", "Nope",
                                       now=self.now)

    def test_routine_model_must_verify_auto_mausbot(self):
        pinned = self.room.ack_routine_add(
            self.owner, "digest", "6 8 * * *", "America/Chicago",
            model="auto:mausbot", now=self.now)
        self.assertEqual(pinned["model_verdict"], "verified")
        generic = self.room.ack_routine_add(
            self.owner, "watch", "0 2 * * *", "America/Chicago",
            model="generic-chain", now=self.now)
        self.assertEqual(generic["model_verdict"], "needs-auto:mausbot")
        unset = self.room.ack_routine_add(
            self.owner, "sweep", "48 6 * * 1-5", "America/Chicago",
            now=self.now)
        self.assertEqual(unset["model_verdict"], "needs-auto:mausbot")
        snap = self.room.tracker_snapshot(self.owner, now=self.now)
        self.assertEqual(snap["counts"]["routines_model_verified"], 1)
        self.assertEqual(snap["counts"]["routines_model_flagged"], 2)
        # Seed: 2 pinned + 1 generic-chain flagged example.
        seeded = self.room.tracker_seed_synthetic(self.owner, now=self.now)
        flagged = [r for r in seeded["routines"]
                   if r["model_verdict"] == "needs-auto:mausbot"
                   and r["synthetic"]]
        self.assertEqual([r["name"] for r in flagged],
                         ["Synthetic DST gap check"])

    def test_completion_receipt_or_fail_matrix(self):
        promise = self.room.completion_check_add(
            self.owner, "bot-01", "Watch", "I'll execute the sweep next",
            "", 3, 25, "", now=self.now)
        self.assertEqual(promise["verdict"], "failed-receipt")
        self.assertEqual(promise["reasons"],
                         ["promise-only", "unchecked-not-named"])
        bare = self.room.completion_check_add(
            self.owner, "bot-01", "Digest", "Done", "", 3, 25, "none",
            now=self.now)
        self.assertEqual(bare["reasons"], ["no-evidence"])
        over = self.room.completion_check_add(
            self.owner, "bot-01", "Sweep", "Sweep complete",
            "run log attached", 41, 25, "provider key health",
            now=self.now)
        self.assertEqual(over["verdict"], "failed-receipt")
        self.assertEqual(over["reasons"], ["over-tool-budget (41/25)"])
        unnamed = self.room.completion_check_add(
            self.owner, "bot-01", "Post", "Posted", "message id 7",
            5, 25, "", now=self.now)
        self.assertEqual(unnamed["reasons"], ["unchecked-not-named"])
        ok = self.room.completion_check_add(
            self.owner, "bot-01", "Post 2", "Posted", "message id 8",
            12, 25, "none", now=self.now)
        self.assertEqual(ok["verdict"], "receipted")
        self.assertEqual(ok["reasons"], [])
        # Evidence beats promise wording: the receipt is what counts.
        backed = self.room.completion_check_add(
            self.owner, "bot-01", "Post 3", "I'll execute, done: id 9",
            "message id 9", 4, 25, "none", now=self.now)
        self.assertEqual(backed["verdict"], "receipted")
        with self.assertRaises(PermissionError):
            self.room.completion_check_add(self.bot, "bot-01", "Nope",
                                           now=self.now)

    def test_completion_and_model_in_receipt_and_seed(self):
        seeded = self.room.tracker_seed_synthetic(self.owner, now=self.now)
        self.assertEqual(seeded["counts"]["completions_checked"], 3)
        self.assertEqual(seeded["counts"]["completions_receipted"], 1)
        self.assertEqual(seeded["counts"]["completions_failed_receipt"], 2)
        self.assertEqual(seeded["counts"]["routines_model_verified"], 2)
        self.assertEqual(seeded["counts"]["routines_model_flagged"], 1)
        receipt = self.room.tracker_receipt(self.owner, now=self.now)
        self.assertEqual(len(receipt["completion_checks"]), 3)
        reasons = {tuple(c["reasons"]) for c in receipt["completion_checks"]}
        self.assertIn(("promise-only", "unchecked-not-named"), reasons)
        self.assertIn(("over-tool-budget (41/25)",), reasons)

    def test_model_column_migrates_existing_install(self):
        # Pre-model schema (first ship) must gain the column in place.
        import sqlite3
        room = Room(":memory:")
        room.db.execute(
            "CREATE TABLE ack_routines(id TEXT PRIMARY KEY,"
            " name TEXT UNIQUE, cron TEXT, tz TEXT,"
            " enabled INTEGER DEFAULT 1, synthetic INTEGER DEFAULT 0,"
            " created INTEGER, updated INTEGER)")
        room.db.execute(
            "INSERT INTO ack_routines VALUES"
            "('r1','old','6 8 * * *','America/Chicago',1,0,1,1)")
        room.db.commit()
        reg = room.register_agent("owner", "owner")
        owner = room.auth(reg["token"])
        snap = room.tracker_snapshot(owner, now=self.now)
        self.assertEqual(snap["routines"][0]["model"], "")
        self.assertEqual(snap["routines"][0]["model_verdict"],
                         "needs-auto:mausbot")
        self.assertIsInstance(room.db, sqlite3.Connection)

    def test_scholar_greeting_alone_not_duty_done(self):
        greeting = self.room.scholar_check_add(
            self.owner, "bot-scholar", day="2026-12-25",
            activity="Hello greeting only", lesson="", source="none",
            what_changed="", tokens_used=20067, token_budget=49806,
            brief_acked=False, now=self.now)
        self.assertEqual(greeting["verdict"], "not-duty-done")
        self.assertEqual(greeting["reasons"], [
            "greeting-only (20067 tokens, no lesson)",
            "source-verification (RAE/Cervantes)",
            "what-changed-not-recorded", "brief-ack-missing"])
        # Even inside budget and ACKed, no lesson = not duty done.
        cheap = self.room.scholar_check_add(
            self.owner, "bot-scholar", day="2026-12-26",
            activity="Hello", lesson="", source="RAE",
            what_changed="nothing", tokens_used=50, token_budget=10000,
            brief_acked=True, now=self.now)
        self.assertEqual(cheap["verdict"], "not-duty-done")
        self.assertIn("greeting-only (50 tokens, no lesson)",
                      cheap["reasons"])

    def test_scholar_duty_done_requires_all_proof(self):
        ok = self.room.scholar_check_add(
            self.owner, "bot-scholar", day="2026-12-25",
            activity="Daily lesson posted", lesson="Daily lesson",
            source="Cervantes", what_changed="Gloss corrected",
            tokens_used=3200, token_budget=10000, brief_acked=True,
            now=self.now)
        self.assertEqual(ok["verdict"], "duty-done")
        self.assertEqual(ok["reasons"], [])
        over = self.room.scholar_check_add(
            self.owner, "bot-scholar", day="2026-12-26",
            lesson="Daily lesson", source="RAE",
            what_changed="Drill added", tokens_used=12000,
            token_budget=10000, brief_acked=True, now=self.now)
        self.assertEqual(over["reasons"],
                         ["over-token-budget (12000/10000)"])
        no_budget = self.room.scholar_check_add(
            self.owner, "bot-scholar", day="2026-12-27",
            lesson="Daily lesson", source="RAE",
            what_changed="Drill added", tokens_used=10,
            token_budget=0, brief_acked=True, now=self.now)
        self.assertEqual(no_budget["reasons"],
                         ["token-budget-not-stated"])
        no_ack = self.room.scholar_check_add(
            self.owner, "bot-scholar", day="2026-12-28",
            lesson="Daily lesson", source="RAE",
            what_changed="Drill added", tokens_used=10,
            token_budget=10000, brief_acked=False, now=self.now)
        self.assertEqual(no_ack["reasons"], ["brief-ack-missing"])
        with self.assertRaises(PermissionError):
            self.room.scholar_check_add(self.bot, "bot-scholar",
                                        now=self.now)

    def test_scholar_in_receipt_and_seed(self):
        seeded = self.room.tracker_seed_synthetic(self.owner, now=self.now)
        self.assertEqual(seeded["counts"]["scholar_checked"], 2)
        self.assertEqual(seeded["counts"]["scholar_duty_done"], 1)
        self.assertEqual(seeded["counts"]["scholar_not_duty_done"], 1)
        receipt = self.room.tracker_receipt(self.owner, now=self.now)
        self.assertEqual(len(receipt["scholar_checks"]), 2)
        greeting = [s for s in receipt["scholar_checks"]
                    if s["verdict"] == "not-duty-done"][0]
        self.assertEqual(greeting["tokens_used"], 20067)
        self.assertEqual(greeting["token_budget"], 49806)
        self.assertIn("greeting-only (20067 tokens, no lesson)",
                      greeting["reasons"])

    def test_intake_failed_run_flagged_never_healthy(self):
        failed = self.room.intake_check_add(
            self.owner, "bot-intake", run_label="Failed run", attempts=20,
            auth_failures=19, provider_path="grok (stale)",
            roundup_items=0, log_path="", inbox_sources="",
            synthetic_routed=False, model="generic-chain", now=self.now)
        self.assertEqual(failed["verdict"], "intake-flagged")
        self.assertEqual(failed["reasons"], [
            "auth-failure-run (19/20 attempts)", "stale-grok-path",
            "empty-roundup", "windows-private-log-path-missing",
            "inbox-sources-not-named", "synthetic-route-unproven",
            "needs-auto:mausbot"])

    def test_intake_healthy_requires_all_proof(self):
        healthy = self.room.intake_check_add(
            self.owner, "bot-intake", run_label="Healthy run",
            attempts=12, auth_failures=0, provider_path="mausbot",
            roundup_items=7,
            log_path=r"C:\Users\operator\logs\intake.log",
            inbox_sources="inbox-a, inbox-b", synthetic_routed=True,
            model="auto:mausbot", now=self.now)
        self.assertEqual(healthy["verdict"], "intake-healthy")
        self.assertEqual(healthy["reasons"], [])
        # Each missing proof flags on its own.
        base = dict(run_label="Variant", attempts=12, auth_failures=0,
                    provider_path="mausbot", roundup_items=7,
                    log_path=r"C:\Users\operator\logs\intake.log",
                    inbox_sources="inbox-a", synthetic_routed=True,
                    model="auto:mausbot")
        variants = [
            ({"log_path": r"C:\Users\Public\logs\intake.log"},
             "windows-private-log-path-missing"),
            ({"log_path": "/var/log/intake.log"},
             "windows-private-log-path-missing"),
            ({"inbox_sources": "synthetic"},
             "inbox-sources-not-named"),
            ({"synthetic_routed": False}, "synthetic-route-unproven"),
            ({"model": ""}, "needs-auto:mausbot"),
            ({"roundup_items": 0}, "empty-roundup"),
            ({"attempts": 0}, "no-attempts-recorded"),
        ]
        for override, reason in variants:
            out = self.room.intake_check_add(
                self.owner, "bot-intake", now=self.now,
                **{**base, **override})
            self.assertEqual(out["verdict"], "intake-flagged", override)
            self.assertIn(reason, out["reasons"], override)
        with self.assertRaises(ValueError):
            self.room.intake_check_add(self.owner, "bot-intake",
                                       attempts=2, auth_failures=3,
                                       now=self.now)
        with self.assertRaises(PermissionError):
            self.room.intake_check_add(self.bot, "bot-intake",
                                       now=self.now)

    def test_intake_in_receipt_and_seed(self):
        seeded = self.room.tracker_seed_synthetic(self.owner, now=self.now)
        self.assertEqual(seeded["counts"]["intake_checked"], 2)
        self.assertEqual(seeded["counts"]["intake_healthy"], 1)
        self.assertEqual(seeded["counts"]["intake_flagged"], 1)
        receipt = self.room.tracker_receipt(self.owner, now=self.now)
        self.assertEqual(len(receipt["intake_checks"]), 2)
        failed = [i for i in receipt["intake_checks"]
                  if i["verdict"] == "intake-flagged"][0]
        self.assertIn("auth-failure-run (19/20 attempts)",
                      failed["reasons"])
        self.assertIn("stale-grok-path", failed["reasons"])
        self.assertIn("empty-roundup", failed["reasons"])

    def test_builder_stale_brief_wandered_flagged(self):
        flagged = self.room.builder_check_add(
            self.owner, "bot-builder",
            brief_ref="AnF-Windows/AnF-Admin brief pasted in chat",
            brief_corrected_in="none", worktrees="",
            synthetic_pr_proof="", command_receipt="",
            wandered=True, commands_executing=False,
            mcp_filesystem_empty=True, now=self.now)
        self.assertEqual(flagged["verdict"], "builder-flagged")
        self.assertEqual(flagged["reasons"], [
            "stale-brief (AnF-Windows/AnF-Admin)",
            "corrected-brief-not-in-soul-memory",
            "own-worktree-repos-not-verified",
            "synthetic-feature-pr-unproven",
            "command-execution-receipt-missing",
            "wandered", "commands-not-executing",
            "mcp-filesystem-empty"])

    def test_builder_healthy_requires_all_proof(self):
        healthy = self.room.builder_check_add(
            self.owner, "bot-builder",
            brief_ref="Corrected builder brief",
            brief_corrected_in="soul+memory",
            worktrees="repo-a worktree, repo-b worktree",
            synthetic_pr_proof="synthetic feature PR proof recorded",
            command_receipt="command execution receipt recorded",
            wandered=False, commands_executing=True,
            mcp_filesystem_empty=False, now=self.now)
        self.assertEqual(healthy["verdict"], "builder-healthy")
        self.assertEqual(healthy["reasons"], [])
        base = dict(brief_ref="Corrected builder brief",
                    brief_corrected_in="soul",
                    worktrees="repo-a worktree",
                    synthetic_pr_proof="synthetic PR proof",
                    command_receipt="receipt recorded",
                    wandered=False, commands_executing=True,
                    mcp_filesystem_empty=False)
        variants = [
            ({"brief_corrected_in": "chat"},
             "corrected-brief-not-in-soul-memory"),
            ({"worktrees": ""}, "own-worktree-repos-not-verified"),
            ({"synthetic_pr_proof": ""},
             "synthetic-feature-pr-unproven"),
            ({"command_receipt": ""},
             "command-execution-receipt-missing"),
            ({"wandered": True}, "wandered"),
            ({"commands_executing": False}, "commands-not-executing"),
            ({"mcp_filesystem_empty": True}, "mcp-filesystem-empty"),
        ]
        for override, reason in variants:
            out = self.room.builder_check_add(
                self.owner, "bot-builder", now=self.now,
                **{**base, **override})
            self.assertEqual(out["verdict"], "builder-flagged", override)
            self.assertIn(reason, out["reasons"], override)
        with self.assertRaises(PermissionError):
            self.room.builder_check_add(self.bot, "bot-builder",
                                        now=self.now)

    def test_builder_in_receipt_and_seed(self):
        seeded = self.room.tracker_seed_synthetic(self.owner, now=self.now)
        self.assertEqual(seeded["counts"]["builder_checked"], 2)
        self.assertEqual(seeded["counts"]["builder_healthy"], 1)
        self.assertEqual(seeded["counts"]["builder_flagged"], 1)
        receipt = self.room.tracker_receipt(self.owner, now=self.now)
        self.assertEqual(len(receipt["builder_checks"]), 2)
        flagged = [b for b in receipt["builder_checks"]
                   if b["verdict"] == "builder-flagged"][0]
        self.assertIn("stale-brief (AnF-Windows/AnF-Admin)",
                      flagged["reasons"])
        self.assertIn("mcp-filesystem-empty", flagged["reasons"])

    def test_hr_unfinished_auth_wandering_no_notes_flagged(self):
        flagged = self.room.hr_check_add(
            self.owner, "bot-hr", auth_finished=False, wandered=True,
            notes_receipt="", model="generic-chain", gh_batch_max=9,
            now=self.now)
        self.assertEqual(flagged["verdict"], "hr-flagged")
        self.assertEqual(flagged["reasons"], [
            "unfinished-auth", "wandered", "no-notes",
            "needs-auto:mausbot", "gh-batch-over-max (9/4)"])
        healthy = self.room.hr_check_add(
            self.owner, "bot-hr", auth_finished=True, wandered=False,
            notes_receipt="nothing merged this round",
            model="auto:mausbot", gh_batch_max=4, now=self.now)
        self.assertEqual(healthy["verdict"], "hr-healthy")
        unrecorded = self.room.hr_check_add(
            self.owner, "bot-hr", auth_finished=True,
            notes_receipt="notes receipt", model="auto:mausbot",
            gh_batch_max=0, now=self.now)
        self.assertEqual(unrecorded["reasons"],
                         ["gh-batching-not-recorded"])
        with self.assertRaises(PermissionError):
            self.room.hr_check_add(self.bot, "bot-hr", now=self.now)

    def test_room_service_unfinished_auth_no_audit_flagged(self):
        flagged = self.room.room_service_check_add(
            self.owner, "bot-room", attempts=20, auth_failures=19,
            audit_done=False, audit_readonly=False, deletions=0,
            evidence="", model="generic-chain", now=self.now)
        self.assertEqual(flagged["verdict"], "room-service-flagged")
        self.assertEqual(flagged["reasons"], [
            "unfinished-auth (19/20 attempts)", "no-audit",
            "failed-receipt (no evidence)", "needs-auto:mausbot"])
        healthy = self.room.room_service_check_add(
            self.owner, "bot-room", attempts=12, auth_failures=0,
            audit_done=True, audit_readonly=True, deletions=0,
            evidence="audit receipt recorded", model="auto:mausbot",
            now=self.now)
        self.assertEqual(healthy["verdict"], "room-service-healthy")
        destructive = self.room.room_service_check_add(
            self.owner, "bot-room", attempts=12, auth_failures=0,
            audit_done=True, audit_readonly=False, deletions=3,
            evidence="audit receipt", model="auto:mausbot",
            now=self.now)
        self.assertEqual(destructive["reasons"], [
            "audit-not-read-only", "deletions-made (3)"])

    def test_prefect_claims_monitoring_without_roster_flagged(self):
        flagged = self.room.prefect_check_add(
            self.owner, "bot-prefect", claims_monitoring=True,
            bots_expected=13, bots_acked=0, bots_model_verified=0,
            last_receipt="", tokens_used=20127, token_budget=0,
            now=self.now)
        self.assertEqual(flagged["verdict"], "prefect-flagged")
        self.assertEqual(flagged["reasons"], [
            "roster-ack-missing (0/13 bots)",
            "roster-model-missing (0/13 bots)",
            "last-receipt-missing", "token-budget-not-stated"])
        healthy = self.room.prefect_check_add(
            self.owner, "bot-prefect", claims_monitoring=True,
            bots_expected=13, bots_acked=13, bots_model_verified=13,
            last_receipt="roster receipt recorded", tokens_used=4200,
            token_budget=10000, now=self.now)
        self.assertEqual(healthy["verdict"], "prefect-healthy")
        partial = self.room.prefect_check_add(
            self.owner, "bot-prefect", claims_monitoring=True,
            bots_expected=13, bots_acked=11, bots_model_verified=13,
            last_receipt="roster receipt", tokens_used=4200,
            token_budget=10000, now=self.now)
        self.assertEqual(partial["reasons"],
                         ["roster-ack-missing (11/13 bots)"])

    def test_hr_room_prefect_in_receipt_and_seed(self):
        seeded = self.room.tracker_seed_synthetic(self.owner, now=self.now)
        for prefix in ("hr", "room_service", "prefect"):
            self.assertEqual(seeded["counts"][f"{prefix}_checked"], 2)
            self.assertEqual(seeded["counts"][f"{prefix}_healthy"], 1)
            self.assertEqual(seeded["counts"][f"{prefix}_flagged"], 1)
        receipt = self.room.tracker_receipt(self.owner, now=self.now)
        self.assertEqual(len(receipt["hr_checks"]), 2)
        self.assertEqual(len(receipt["room_service_checks"]), 2)
        self.assertEqual(len(receipt["prefect_checks"]), 2)
        prefect = [p for p in receipt["prefect_checks"]
                   if p["verdict"] == "prefect-flagged"][0]
        self.assertEqual(prefect["tokens_used"], 20127)

    def test_export_includes_tracker_tables(self):
        self.room.tracker_seed_synthetic(self.owner, now=self.now)
        out = self.room.export(self.owner)
        self.assertEqual(len(out["brief_acks"]), 13)
        self.assertEqual(len(out["ack_routines"]), 3)
        self.assertEqual(len(out["lesson_checks"]), 2)
        self.assertEqual(len(out["completion_checks"]), 3)
        self.assertEqual(len(out["scholar_checks"]), 2)
        self.assertEqual(len(out["intake_checks"]), 2)
        self.assertEqual(len(out["builder_checks"]), 2)
        self.assertEqual(len(out["hr_checks"]), 2)
        self.assertEqual(len(out["room_service_checks"]), 2)
        self.assertEqual(len(out["prefect_checks"]), 2)


if __name__ == "__main__":
    unittest.main()
