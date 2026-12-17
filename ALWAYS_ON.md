# Always-on plumbing + independent eval verdicts (Dec 17, 2026)

From the Sean / Waku study (sent reel on self-improving agents, the
channel's uploads, and the primary repo read via API). Original code
only: no code, prompts, look, brand, whiteboards, or docs copied.
Coverage, honestly: 33 of 131 YouTube titles seen, descriptions or
chapters for about ten, no video watched or transcript read in full;
5 Instagram posts of an unknown total; TikTok/Douyin/RedNote/Bilibili
unstudied. **Not exhaustive.** The repo study is the load-bearing part:
README, architecture, evals, status, security, tree, releases, issues,
and code spot-checks of the loop, retrieval gate, consolidation,
release gate, and approvals table.

## What the study actually found

The teaching is good and the status honesty is exemplary, but the
headline runs ahead of the code in three places that matter to us:

- The reel's eval-gated self-improvement (propose, eval against the
  incumbent, keep or revert, never self-grade) is **not in the repo**.
  Its self-modification tools -- create a skill, rewrite standing
  preferences, manage memory -- are allow-without-asking, live the
  same session, no eval, no diff, no revert. Our learn gate (evidence,
  PR, green CI, independent review) is already stricter; this round
  builds the missing verdict core properly instead of importing theirs.
- The release gate opens when the judge is skipped for lack of a key.
  Refused here in code: a skipped judge is blocked, never a pass.
- Gateways open by default, a coding delegate allowed unasked, and
  self-declared read-only hints trusted. All inverted or refused below.

The genuinely mineable parts are the boring state machines and the
deterministic checks, which is what was built.

## Dedup against this repo (through #98, checked before building)

| Candidate | Already here | Verdict |
|---|---|---|
| Idempotent GitHub delivery | `github_sync` by delivery_id; automation runs unique per recipe+event | Kept. Generic inbox was still missing |
| Interval scheduling | routines (`work.py`, interval minutes, drifts from run time) and automation schedule buckets | Kept. No wall-clock, no zone, no DST, no missed-occurrence policy anywhere |
| Parked desk step | `desk.WorkflowReplay` in memory, hash-bound; `deskguard.BoundApproval` target-bound, allow-once | Kept for the desk. Nothing persistent for partner calls, no expiry, no stored exact arguments |
| Approval classes / waiting lanes | `lanes`, `foldmap`, decisions | Kept. They park work; they do not store an executable call |
| Verifier is not the builder | `core.verify_task` | Kept and extended: eval proposer never grades |
| Regression eval shape | `joblife.regression_eval` (one real failed task) | Kept. No incumbent-vs-candidate verdict, no must-pass, no history |
| Guard pilot, desk safety, queue, wake slices | guard/, desk*, hands_free | Untouched; timers here are the schedule core a wake slice can stand on, not a second wake |
| Outbox, SILENT, double-delivery guard | nothing | Built |
| Grounded numbers, turn checks, status honesty | nothing (job tiles have a skeleton *state*, not a claim checker) | Built |
| Memory vetoes, retrieval gate, tools-off final answer | AnF's lane, not this repo | Queued for AnF, not duplicated here |

## Built: `kevoroom/alwayson.py` (+ Room facade)

- **Event inbox.** One row = one event, unique per source + external
  id. A redelivery is a named no-op; a redelivery whose payload changed
  is flagged and the first copy kept. Leased claims, so a crashed
  worker's work returns to pending; only the current claimant can
  finish an event (the update itself is claimant-scoped); bounded
  backoff, then dead and visible in the waiting list.
- **Wall-clock timers.** Once / daily / weekdays / weekly / monthly in
  the timer's own zone, recurrence computed by code, series advanced
  before downstream work runs so a failing job never ends a schedule.
  09:00 stays 09:00 across DST; a nonexistent spring-forward time
  shifts forward by the gap; an ambiguous fall-back time fires once, at
  the first occurrence; the 31st clamps to the month's last day, named.
  Missed while down: only the latest occurrence fires, only inside its
  grace window, skipped counts recorded. Years of downtime are walked
  in full -- a recurring series is never disabled by a loop cap -- and
  a one-shot that never fired ends expired and named, not fired late.
  Zones: system IANA when present, a small built-in table otherwise
  (Windows Python ships no tz database), unknown zones refused.
- **Parked approvals.** Exact action + arguments stored with a SHA-256
  at park time, one parked call per conversation so a yes is never
  ambiguous, expiry, owner-only. The yes executes the stored call; no
  model is re-asked. Tampered arguments refused with nothing run,
  allow-once, executor failure terminal (uncertain outcome, never
  auto-retried), secret-like errors withheld. No executor ships here;
  wiring decides which actions exist at all.
- **Outbox.** One row per idempotency key, SILENT or empty makes no
  row, bounded backoff then dead, the key travels to the sender so a
  channel that can dedup does. The crash window the study admitted --
  channel accepted, process died before marking sent -- becomes
  `uncertain` and waits for the owner; it is never resent on a guess.
  That is deliberately stronger than the studied design.
- **Independent eval verdicts.** Frozen cases with a hash, grader must
  not be the proposer, unrun cases refused, keep only on strictly
  beating the incumbent with no must-pass failure and any required
  judge actually passing. Equal keeps the incumbent; regressions in a
  kept candidate are named; promotion is a separate owner act and a
  revert verdict cannot be promoted around. History is queryable.
- **Turn checks.** Grounded numbers (all of them, not 90% -- the
  invented one is the point; copied-number-wrong-claim is the named
  limit), errors surfaced, time budget in minutes of local hardware,
  not dollars. n/a with a reason, never a quiet pass. Post-hoc only:
  they never block or rewrite a reply.
- **Status honesty.** live / built-unverified / fake-only / skeleton,
  with a checker that refuses the live label when the evidence says
  fake, mock, synthetic, or UNVERIFIED. This module's own status is in
  `OWN_STATUS` and contains no live entry.

Approval fatigue is a design input, not an afterthought: one waiting
list batches parked calls, next timers, dead or uncertain sends, and
dead events, so the owner sees one list instead of a drip of cards.

## Allocation verdicts for the other apps

- **AnF (queued, gated):** deterministic memory vetoes (ops-state,
  memory-state, restatement, report cap -- each born from a dated live
  bug, model proposes and code vetoes); tools-off final answer at the
  iteration cap plus wall-clock and no-progress stops, because local
  hardware's scarce resource is minutes and RAM; timer semantics from
  this core under the wake slice, plus the OS alarm backstop the
  studied design also lacks; turn checks in the morning report.
  Retrieval gating only as a deterministic pre-gate first -- an extra
  model call per turn on 8 GB may cost more than the retrieval.
- **AnFBooks (queued, gated):** grounded-numbers check on AI summaries
  and answers about a book -- page counts, chapter numbers, and quoted
  figures must appear in the source text, n/a when the answer carries
  no numbers. Nothing else forced; voices are untouched by this study.
- **AnFSpanish (queued, gated):** the studied repo has an open issue
  where non-English prompts cannot trigger skills because matching is
  keyword-based. Our trigger and intent matching must be tested *in
  Spanish* (accents present and absent, voseo and regional forms), and
  grounded checks apply to AI answers about a learner's own book.
- **Process:** study folders with an enforced shape and no import path
  into product code; a status file rewritten whole, never appended,
  with its claims checked by a test -- the checker above is that test's
  core.

## Refused

Hosted memory and team spaces, credits or paid tiers, external
scorers, cloud memory defaults (local-AI and ad-free rules); gateways
open by default; an unasked coding delegate; trusting self-declared
read-only hints; self-modification without eval or approval; a release
gate that opens on a skipped judge; same-family judging presented as
independent; a 102 KB dashboard monolith and anyone's look; graph
triage on 8 GB until measured (a small classifier may evict the main
model); skill import without the review gate, since skills are
instructions and instructions are code.

## UNVERIFIED

Everything live. Tests use fake clocks, fake senders, and fake
executors: no real partner traffic, no channel, no webhook, no
background ticker, no HTTP route yet (library plus Room facade), no
wake-from-sleep or OS alarm, no live morning. Timers fire only while a
tick runs. Built-in zone table covers the listed US zones, Nairobi,
UTC, and fixed offsets; other zones need the system IANA database.
Concurrency is guarded by conditional updates, not proven under real
parallel tickers.
