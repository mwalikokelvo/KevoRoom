"""Failure drills, Dec 17 2026 (FAILURE_DRILLS.md).

Each test is one way the room used to fail silently or forever --
crash-loops that never died, zombies that could still write, poison
rows blocking a tick, a 429 ignored into a thundering herd, work
stranded invisibly -- plus pins for what was already right (disk
full, backward clock). Deterministic throughout: fake clocks via
``now=``, id-hash jitter, backdated rows. No sleeps, no randomness,
no sockets.
"""
import sqlite3, time, unittest
from datetime import datetime, timezone
from unittest import mock

from kevoroom import alwayson as ao
from kevoroom import automation
from kevoroom.core import Room
from kevoroom.hardening import RateLimiter, RateLimitError
from kevoroom.prompting import GATE_TEMPLATE as GATE
from kevoroom.server import _scheduler_cycle, health


def ts(y, mo, d, h=0):
    return int(datetime(y, mo, d, h, tzinfo=timezone.utc).timestamp())


class DrillBase(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        self.owner = self.room.auth(
            self.room.register_agent("owner", "owner")["token"])
        self.bot = self.room.auth(self.room.register_agent(
            "builder", "builder", ["read", "post", "claim"])["token"])
        self.other = self.room.auth(self.room.register_agent(
            "reviewer", "reviewer", ["read", "verify"])["token"])
        self.now = ts(2026, 12, 17, 18)


class EventDrills(DrillBase):
    def test_crash_loop_event_dies_without_polite_failure(self):
        ev = ao.record_event(self.room, self.bot, "s", "poison", now=self.now)
        t = self.now
        for _ in range(20):  # claim, crash, never fail_event
            got = ao.claim_events(self.room, self.bot, lease_seconds=60, now=t)
            if not got:
                break
            t += 61
        self.assertEqual(got, [])  # budget spent, not claimable forever
        dead = ao.waiting_list(self.room, self.owner, now=t)["dead_events"]
        self.assertEqual([d["id"] for d in dead], [ev["id"]])
        self.assertIn("crash-loop", dead[0]["detail"])
        # Owner can replay it after fixing the cause; nobody else can.
        with self.assertRaises(PermissionError):
            ao.requeue_dead(self.room, self.bot, "event", ev["id"], now=t)
        ao.requeue_dead(self.room, self.owner, "event", ev["id"], now=t)
        self.assertEqual(len(ao.claim_events(self.room, self.bot, now=t)), 1)

    def test_zombie_holder_cannot_write_after_reclaim(self):
        ev = ao.record_event(self.room, self.bot, "s", "e", now=self.now)
        old = ao.claim_events(self.room, self.bot, lease_seconds=60,
                              now=self.now)[0]
        # Same agent, new incarnation, after the lease: new token.
        new = ao.claim_events(self.room, self.bot, now=self.now + 61)[0]
        self.assertNotEqual(old["claim_token"], new["claim_token"])
        with self.assertRaises(PermissionError):  # zombie finishes first
            ao.complete_event(self.room, self.bot, ev["id"], now=self.now + 62,
                              claim_token=old["claim_token"])
        with self.assertRaises(PermissionError):  # no token, no write
            ao.fail_event(self.room, self.bot, ev["id"], now=self.now + 62)
        out = ao.complete_event(self.room, self.bot, ev["id"],
                                now=self.now + 62,
                                claim_token=new["claim_token"])
        self.assertEqual(out["status"], "done")
        with self.assertRaises(ValueError):  # done never replays
            ao.requeue_dead(self.room, self.owner, "event", ev["id"],
                            now=self.now + 63)

    def test_expired_lease_cannot_complete_and_bad_leases_refused(self):
        ev = ao.record_event(self.room, self.bot, "s", "e", now=self.now)
        got = ao.claim_events(self.room, self.bot, lease_seconds=60,
                              now=self.now)[0]
        with self.assertRaises(PermissionError):  # a year late, unreclaimed
            ao.complete_event(self.room, self.bot, ev["id"],
                              now=self.now + 365 * 86400,
                              claim_token=got["claim_token"])
        for bad in (-99999, 0, 9, 86401, True, "soon"):
            with self.assertRaises(ValueError):
                ao.claim_events(self.room, self.bot, lease_seconds=bad,
                                now=self.now)
        with self.assertRaises(ValueError):  # would mark live sends uncertain
            ao.send_outbox(self.room, self.owner, lambda m: True,
                           now=self.now, lease_seconds=-1)

    def test_corrupt_event_isolated_not_fatal(self):
        bad = ao.record_event(self.room, self.bot, "s", "bad", now=self.now)
        ao.record_event(self.room, self.bot, "s", "good", now=self.now + 1)
        self.room.db.execute("UPDATE ao_events SET payload='{bad' WHERE id=?",
                             (bad["id"],))
        self.room.db.commit()
        got = ao.claim_events(self.room, self.bot, now=self.now + 2)
        self.assertEqual([g["external_id"] for g in got], ["good"])
        dead = ao.waiting_list(self.room, self.owner,
                               now=self.now + 2)["dead_events"]
        self.assertIn("corrupt", dead[0]["detail"])

    def test_inbox_full_refuses_new_but_answers_duplicates(self):
        with mock.patch.object(ao, "MAX_PENDING_PER_SOURCE", 3):
            for i in range(3):
                ao.record_event(self.room, self.bot, "flood", f"e{i}",
                                now=self.now)
            with self.assertRaises(PermissionError):
                ao.record_event(self.room, self.bot, "flood", "e3",
                                now=self.now)
            dup = ao.record_event(self.room, self.bot, "flood", "e0",
                                  now=self.now)  # redelivery still answered
            self.assertTrue(dup["duplicate"])
            ao.record_event(self.room, self.bot, "calm", "e0",
                            now=self.now)  # other sources unaffected
        with mock.patch.object(ao, "MAX_OUTBOX_WAITING", 2):
            ao.enqueue_outbox(self.room, self.bot, "k1", "room", "a",
                              now=self.now)
            ao.enqueue_outbox(self.room, self.bot, "k2", "room", "b",
                              now=self.now)
            with self.assertRaises(PermissionError):
                ao.enqueue_outbox(self.room, self.bot, "k3", "room", "c",
                                  now=self.now)
            self.assertTrue(ao.enqueue_outbox(
                self.room, self.bot, "k1", "room", "a",
                now=self.now)["duplicate"])


class OutboxDrills(DrillBase):
    def test_retry_after_honoured_and_not_fatal(self):
        row = ao.enqueue_outbox(self.room, self.bot, "k", "room", "hi",
                                now=self.now)
        def limited(m):
            raise ao.RateLimited(3600, "slow down")
        t = self.now
        for _ in range(8):  # more 429s than the whole dead-letter budget
            out = ao.send_outbox(self.room, self.owner, limited, now=t)
            self.assertEqual(out["dead"], [])
            entry = out["retried"][0]
            self.assertTrue(entry["rate_limited"])
            self.assertGreaterEqual(entry["available_at"], t + 3600)
            self.assertLess(entry["available_at"], t + 3600 + 300)
            t = entry["available_at"]
        stored = self.room.db.execute(
            "SELECT attempts, detail FROM ao_outbox WHERE id=?",
            (row["id"],)).fetchone()
        self.assertEqual(stored["attempts"], 0)  # budget untouched
        self.assertIn("rate limited", stored["detail"])
        # A plain exception carrying retry_after counts too, clamped.
        class Channel429(Exception):
            retry_after = 10 ** 9
        def huge(m):
            raise Channel429()
        out = ao.send_outbox(self.room, self.owner, huge, now=t)
        self.assertLess(out["retried"][0]["available_at"], t + 86400 + 300)
        # And the row still delivers once the channel opens.
        out = ao.send_outbox(self.room, self.owner, lambda m: True,
                             now=out["retried"][0]["available_at"])
        self.assertEqual(out["sent"], [row["id"]])

    def test_retry_herd_spreads_deterministically(self):
        # Fixed ids: spread is a fact, not a coin flip.
        self.assertEqual({ao._jitter(f"row-{i}", 1, 10) for i in range(30)},
                         {0, 1, 2, 3, 4})
        self.assertGreater(len({ao._jitter(f"row-{i}", 1, 3600)
                                for i in range(30)}), 20)
        self.assertEqual(ao._jitter("row-7", 2, 600),
                         ao._jitter("row-7", 2, 600))  # same in, same out
        for i in range(30):
            ao.enqueue_outbox(self.room, self.bot, f"k{i}", "room", "hi",
                              now=self.now)
        out = ao.send_outbox(self.room, self.owner, lambda m: False,
                             now=self.now)
        times = [r["available_at"] for r in out["retried"]]
        self.assertEqual(len(times), 30)
        self.assertTrue(all(self.now + 10 <= t < self.now + 15 for t in times))
        self.assertGreater(len(set(times)), 1)  # not one synchronised second

    def test_send_batch_capped_backlog_drains_over_ticks(self):
        for i in range(7):
            ao.enqueue_outbox(self.room, self.bot, f"k{i}", "room", "hi",
                              now=self.now + i)
        sizes = []
        for _ in range(3):
            out = ao.send_outbox(self.room, self.owner, lambda m: True,
                                 now=self.now + 100, limit=3)
            sizes.append(len(out["sent"]))
        self.assertEqual(sizes, [3, 3, 1])


class TimerAndApprovalDrills(DrillBase):
    def make_timer(self, name, due):
        t = ao.create_timer(self.room, self.owner, name, "once", "09:00",
                            "UTC", on_date="2026-12-20", now=self.now)
        self.room.db.execute("UPDATE ao_timers SET next_utc=? WHERE id=?",
                             (due, t["id"]))
        self.room.db.commit()
        return t

    def test_poison_timer_does_not_block_good_timer(self):
        bad = self.make_timer("poison", self.now - 10)
        self.make_timer("good", self.now)
        self.room.db.execute("UPDATE ao_timers SET payload='{bad' WHERE id=?",
                             (bad["id"],))
        self.room.db.commit()
        out = ao.timers_tick(self.room, self.owner, now=self.now)
        self.assertEqual([f["timer"] for f in out["fired"]], ["good"])
        self.assertEqual([e["timer"] for e in out["errors"]], ["poison"])
        # Visible every tick, never silently auto-disabled; owner cancels.
        out = ao.timers_tick(self.room, self.owner, now=self.now + 60)
        self.assertEqual([e["timer"] for e in out["errors"]], ["poison"])
        ao.cancel_timer(self.room, self.owner, "poison", now=self.now + 61)
        out = ao.timers_tick(self.room, self.owner, now=self.now + 62)
        self.assertEqual(out["errors"], [])

    def test_backward_clock_fires_nothing_early(self):
        self.make_timer("later", self.now + 3600)
        for t in (self.now, self.now - 86400, self.now + 3599):
            self.assertEqual(ao.timers_tick(self.room, self.owner,
                                            now=t)["fired"], [])
        self.assertEqual(len(ao.timers_tick(self.room, self.owner,
                                            now=self.now + 3600)["fired"]), 1)

    def test_crashed_approval_surfaces_and_owner_resolves(self):
        parked = ao.park_approval(self.room, self.bot, "room.queue_task",
                                  {"title": "x"}, "please", now=self.now)
        # Process died mid-executor: executing, outcome unknown.
        self.room.db.execute(
            "UPDATE ao_approvals SET status='executing', updated=? WHERE id=?",
            (self.now, parked["id"]))
        self.room.db.commit()
        fresh = ao.waiting_list(self.room, self.owner, now=self.now + 60)
        self.assertEqual(fresh["uncertain_approvals"], [])  # may be live
        with self.assertRaises(ValueError):
            ao.resolve_executing(self.room, self.owner, parked["id"],
                                 "failed", now=self.now + 60)
        stale = ao.waiting_list(self.room, self.owner, now=self.now + 901)
        self.assertEqual([a["id"] for a in stale["uncertain_approvals"]],
                         [parked["id"]])
        with self.assertRaises(PermissionError):
            ao.resolve_executing(self.room, self.bot, parked["id"],
                                 "failed", now=self.now + 901)
        out = ao.resolve_executing(self.room, self.owner, parked["id"],
                                   "failed", now=self.now + 901)
        self.assertEqual(out["status"], "failed")
        with self.assertRaises(ValueError):  # never re-run on a guess
            ao.approve_parked(self.room, self.owner, parked["id"],
                              {"room.queue_task": lambda a: None},
                              now=self.now + 902)


class TaskAndRunnerDrills(DrillBase):
    def setUp(self):
        super().setUp()
        self.room.create_room(self.owner, "ops")
        self.room.add_member(self.owner, "ops", self.bot["id"])

    def test_expired_task_claim_cannot_heartbeat_or_complete(self):
        t = self.room.create_task(self.owner, "ops", "Work", gate=GATE)
        self.room.claim_task(self.bot, t["task_id"])
        self.room.db.execute("UPDATE tasks SET lease_expires=0 WHERE id=?",
                             (t["task_id"],))
        self.room.db.commit()
        with self.assertRaises(PermissionError):  # no resurrection
            self.room.heartbeat_claim(self.bot, t["task_id"])
        with self.assertRaises(PermissionError):  # no zombie completion
            self.room.complete_task(self.bot, t["task_id"], evidence="done")
        self.room.claim_task(self.bot, t["task_id"])  # reclaim is the way
        self.assertTrue(self.room.heartbeat_claim(self.bot,
                                                  t["task_id"])["ok"])
        self.assertEqual(self.room.complete_task(
            self.bot, t["task_id"], evidence="done")["status"], "In review")

    def test_future_heartbeat_is_not_presence(self):
        self.room.db.execute(
            "UPDATE agents SET last_heartbeat=? WHERE id=?",
            (int(time.time()) + 86400, self.bot["id"]))
        self.room.db.commit()
        seen = {p["id"]: p["online"] for p in self.room.presence(self.owner)}
        self.assertFalse(seen[self.bot["id"]])

    def test_crashed_runner_can_run_again(self):
        runner = self.room.auth(self.room.register_agent(
            "laptop-runner", "runner", ["claim"])["token"])
        self.room.add_member(self.owner, "ops", runner["id"])
        self.room.runner_register(self.owner, runner["id"], "laptop",
                                  "local", ["KevoRoom"], ["git_status"])
        t = self.room.create_task(self.owner, "ops", "Job", repo="KevoRoom",
                                  gate=GATE)
        self.room.runner_claim(runner, t["task_id"])
        run = self.room.runner_start_run(runner, t["task_id"], "git_status")
        with self.assertRaises(PermissionError):  # fresh run still blocks
            self.room.runner_start_run(runner, t["task_id"], "git_status")
        # Crash: heartbeat stops far past max runtime; claim re-held.
        self.room.db.execute(
            "UPDATE runner_runs SET heartbeat=? WHERE id=?",
            (int(time.time()) - 86400, run["run_id"]))
        self.room.db.execute(
            "UPDATE tasks SET lease_expires=? WHERE id=?",
            (int(time.time()) + 3600, t["task_id"]))
        self.room.db.commit()
        again = self.room.runner_start_run(runner, t["task_id"], "git_status")
        self.assertEqual(again["status"], "running")
        old = self.room.db.execute(
            "SELECT status, summary FROM runner_runs WHERE id=?",
            (run["run_id"],)).fetchone()
        self.assertEqual(old["status"], "aborted")  # never completed
        self.assertIn("stale", old["summary"])


class AutomationDrills(DrillBase):
    def setUp(self):
        super().setUp()
        self.room.create_room(self.owner, "ops")

    def recipe(self, **kw):
        base = {"name": "r", "room": "ops", "trigger": "blocker_stale",
                "trigger_config": {"stale_hours": 1},
                "action": "queue_task",
                "action_config": {"title": "Fix {task}"}, "enabled": True}
        base.update(kw)
        return self.room.automation_create(self.owner, base)

    def blocked(self, title, updated):
        room_id = self.room.db.execute(
            "SELECT id FROM rooms WHERE name='ops'").fetchone()[0]
        self.room.db.execute(
            "INSERT INTO tasks(id,room_id,title,repo,status,owner_id,"
            "lease_expires,evidence,verifier_id,created,updated,prompt_gate) "
            "VALUES(?,?,?,'','Blocked',NULL,0,NULL,NULL,?,?,'')",
            (f"task-{updated}", room_id, title, updated, updated))
        self.room.db.commit()

    def test_failed_automation_backs_off_then_dies_and_unblocks_queue(self):
        t0 = int(time.time())
        # Poison first in scan order (rendered title is secret-like and
        # refused), a good blocker behind it.
        self.blocked("token: abcdefgh12345678", t0 - 90000)
        self.blocked("ordinary stuck thing", t0 - 80000)
        self.recipe()
        out = automation.automation_tick(self.room, self.owner, now=t0)
        statuses = [r["status"] for r in out["results"][0]["runs"]]
        self.assertEqual(statuses, ["failed", "done"])  # queue not blocked
        out = automation.automation_tick(self.room, self.owner, now=t0 + 60)
        self.assertEqual(out["results"][0]["runs"], [])  # backing off, no row
        t = t0
        for wait, want in ((301, "failed"), (1801, "failed"), (7201, "dead")):
            t += wait
            out = automation.automation_tick(self.room, self.owner, now=t)
            self.assertEqual([r["status"] for r in out["results"][0]["runs"]],
                             [want])
        out = automation.automation_tick(self.room, self.owner, now=t + 999999)
        self.assertEqual(out["results"][0]["runs"], [])  # dead stays dead
        rows = self.room.db.execute(
            "SELECT COUNT(*) FROM automation_runs WHERE status IN "
            "('failed','dead')").fetchone()[0]
        self.assertEqual(rows, 4)  # bounded, not one row per tick forever

    def test_poison_recipe_does_not_block_others(self):
        gone = self.recipe(name="poison", trigger="schedule",
                           trigger_config={"interval_minutes": 60},
                           action="post_digest",
                           action_config={"title": "Digest"})
        self.recipe(name="good", trigger="schedule",
                    trigger_config={"interval_minutes": 60},
                    action="post_digest", action_config={"title": "Digest"})
        self.room.db.execute(
            "UPDATE automation_recipes SET room_id='vanished' WHERE id=?",
            (gone["id"],))
        self.room.db.commit()
        out = automation.automation_tick(self.room, self.owner)
        by_name = {r["recipe"]: r for r in out["results"]}
        self.assertEqual(by_name["poison"]["status"], "error")
        self.assertEqual(by_name["good"]["runs"][0]["status"], "done")

    def test_scheduler_poison_automation_still_runs_routines(self):
        ran = []
        self.room.automation_tick = lambda owner: (_ for _ in ()).throw(
            RuntimeError("poison"))
        self.room.routines_tick = lambda owner: ran.append("routines")
        out = _scheduler_cycle(self.room)
        self.assertEqual(ran, ["routines"])
        self.assertEqual(out["errors"], ["automation"])
        audit = self.room.db.execute(
            "SELECT detail FROM audit WHERE action='scheduler_error'"
        ).fetchone()
        self.assertIn("automation", audit[0])  # named, never bare pass


class ServerAndDiskDrills(DrillBase):
    def test_health_reports_broken_db(self):
        self.assertEqual(health(self.room)[0], 200)
        self.room.db.close()
        code, body = health(self.room)
        self.assertEqual(code, 503)
        self.assertFalse(body["ok"])

    def test_429_carries_retry_after(self):
        clock = [1000.0]
        limiter = RateLimiter({"default": (2, 60)}, clock=lambda: clock[0])
        limiter.check("k"); limiter.check("k")
        clock[0] += 10
        with self.assertRaises(RateLimitError) as caught:
            limiter.check("k")
        self.assertIsInstance(caught.exception, PermissionError)
        self.assertEqual(caught.exception.retry_after, 51)

    def test_disk_full_is_atomic_and_recovers(self):
        ao.record_event(self.room, self.bot, "s", "first", now=self.now)
        self.room.db.execute("VACUUM")
        pages = self.room.db.execute("PRAGMA page_count").fetchone()[0]
        self.room.db.execute(f"PRAGMA max_page_count={pages}")
        failed = None
        for i in range(50):
            try:
                ao.record_event(self.room, self.bot, "s", f"big{i}",
                                payload={"x": "y" * 19000}, now=self.now)
            except sqlite3.OperationalError:
                failed = f"big{i}"
                break
        self.assertIsNotNone(failed, "disk-full drill never filled the DB")
        self.room.db.rollback()
        self.assertIsNone(self.room.db.execute(
            "SELECT 1 FROM ao_events WHERE external_id=?",
            (failed,)).fetchone())  # no partial row
        self.room.db.execute("PRAGMA max_page_count=1073741823")
        out = ao.record_event(self.room, self.bot, "s", failed,
                              payload={"x": "y" * 19000}, now=self.now)
        self.assertFalse(out["duplicate"])  # usable again, nothing lost


if __name__ == "__main__":
    unittest.main()
