# Failure drills — Dec 17, 2026

Theme: crash-loops die, zombies can't write, poison is isolated, 429 is
honoured, nothing strands silently. Original code, stdlib only. The
tests are the harness (`tests/test_failure_drills.py`, 20 tests, fake
clocks / id-hash jitter / backdated rows, no sleeps, no sockets); no
chaos framework, no scale theatre. This is a 4-partner loopback room:
correctness under failure, not a cloud queue.

## The five reproduced bugs, fixed

1. **Crash-loop poison never died.** Expired event claims returned to
   pending without counting an attempt, so a worker crashing before
   `fail_event` looped forever. Now reclaim counts the attempt; past
   the budget the event is `dead`, named, in the waiting list, and the
   owner may `requeue_dead` it. Recovery stays immediate (no extra
   backoff on top of the lost lease). Trade, stated: a legit slow
   worker on a too-short lease now burns attempts — that is the point;
   leases are validated 10s..1d (claim) / 10s..1h (outbox), negative
   and endless leases refused, not quietly clamped.
2. **No fencing.** Claimant id alone let an expired holder complete a
   year later, and a restarted bot's zombie incarnation write over its
   own new claim. Each claim now mints a `claim_token`; complete/fail
   require that token **and** a live lease, in the check and the CAS.
   API change was cheap (no facade/HTTP callers for complete/fail yet).
   Tasks got the 90%: heartbeat/complete require `lease_expires > now`
   (no resurrection, no zombie completion). Remainder named: tasks
   have no per-claim token, so same-agent incarnations inside one live
   lease are still one identity.
3. **Approval crash stranded invisibly.** `executing` had no lease, no
   reaper, no waiting-list row. Stale `executing` (>15 min) now
   surfaces as `uncertain_approvals`; only the owner resolves it
   (`resolve_executing`, executed/failed after looking at the real
   thing), never auto-re-executed, and a fresh row that may be a live
   executor is refused. Same shape as the outbox crash window.
4. **429 ignored + thundering herd.** A sender may raise
   `alwayson.RateLimited(retry_after=…)` or any exception carrying
   `retry_after`: clamped 1s..1d, the row waits at least that long,
   and the dead-letter budget is **not** burned (being told to slow
   down is not a delivery failure). All event/outbox backoff carries
   deterministic id-hash jitter (same row+attempt, same second; a
   backlog never retries in one synchronised second). `send_outbox`
   is batch-capped (`limit=50`), so a week of backlog drains over
   ticks. Inbound too: the rate limiter's 429 now carries a real
   `Retry-After` header.
5. **Poison killed the tick.** One corrupt timer aborted every timer,
   every tick, forever; a poison recipe aborted automation; and the
   scheduler's single bare `except: pass` let automation silently
   block routines. Now: per-timer and per-recipe isolation with named
   errors (corrupt timer errors visibly each tick, not auto-disabled —
   the owner cancels it), corrupt event payloads die named at claim,
   and the scheduler isolates automation/routines/optimizer and audits
   failures.

## Also in this round

- **Automation dead letter:** failed events back off 5m/30m/2h, the
  4th failure writes one `dead` row and is skipped thereafter —
  bounded rows, nothing behind it starves. `now=` threads retry math
  only; `_act` internals keep the real clock.
- **Runner stale-run reaper:** a run whose heartbeat stopped past max
  runtime is aborted named on the next start (never completed on a
  guess), expired locks dropped; a crashed runner can run again
  without revoke/re-register. A fresh `abort_requested` still blocks.
- **Honest `/health`:** the DB must answer, else 503.
- **Backpressure:** 500 waiting events per source, 500 waiting sends;
  dedup is answered before the cap, other sources unaffected, and
  owner-approved reserved replies are never capped out.
- **Dead-letter replay:** owner `requeue_dead` for events/outbox;
  done/sent never replay, uncertain keeps its own verb.
- **Pins for what was already right:** disk-full is atomic and
  recovers (`PRAGMA max_page_count`, no partial row); a backward clock
  fires nothing early; a future heartbeat is skew, not presence.

## Known limits, deliberately not this PR

- **Shared SQLite connection** (one connection, no WAL/`busy_timeout`;
  unlocked send/approve can interleave with a locked thread's implicit
  transaction). Real, but a refactor; always-on has no HTTP wiring
  yet, so today it is single-ticker by construction. Queue it with
  wiring, windows-safe test first.
- **Automation split commit:** action commits, then the run row; a
  crash between can duplicate a task/message next tick. Inverting
  loses the action instead. Documented, not half-fixed.
- **Routine advance-order:** `next_run` advances before work is
  created; a failure can lose one occurrence. Queued (check the
  ask-before-run path before touching).
- Wall-clock leases stretch under a backward clock jump (inherent);
  no sender timeout is enforceable synchronously (batch cap is the
  lever); fixed-window limiter allows a boundary burst (acceptable on
  loopback); claim order can let one source go first (caps bound it,
  round-robin is theatre here); there is no cache, so no stampede to
  test; `LocalFileLock` holders still have no `assert_held`.
- **UNVERIFIED:** live ticker, a real channel 429, real device. Always-on
  is still library+facade, not HTTP-wired, so all of this is
  built-unverified until a live ticker runs it. Independent review owed.
