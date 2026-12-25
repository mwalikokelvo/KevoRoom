# Brief ACK tracker + routine nextRun proof

Adopted slice, Dec 25 2026. A partner-bot fleet each received a role
brief and each runs cron routines in a named time zone; the room owed
two proofs: who acknowledged their brief, and when each routine next
fires. `kevoroom/ack_tracker.py` is that ledger. Original code;
patterns only from OpenMausBot (Apache-2.0) — per-bot brief
distribution with acknowledgement, cron routines pinned to an IANA
zone with a computed next run. Nothing copied.

## What it is

- **Brief rows** — one per (bot, brief title, version). State is
  derived, never stored: `acked` once an ack time is recorded,
  `stale` when still unacked past its stale window (default 48h),
  else `pending`. Re-sending clears the ack and restarts the clock.
  Duplicate rows are refused; re-send instead.
- **Routine proof rows** — name + 5-field cron + IANA zone + enabled
  flag, with `next_run` computed on read (epoch, local ISO with
  offset, UTC ISO, DST-gap flag). This is a proof ledger, **not an
  executor**: execution stays with `work.routines` / automation.
  Nothing here fires, sends, approves, merges, releases, or spends.
- **Cron** — minute hour day-of-month month day-of-week; `*`, lists,
  ranges, steps, `JAN`-`DEC` / `SUN`-`SAT` names, 7 = Sunday. Both
  day fields restricted = standard cron OR semantics.
- **DST** — reuses `alwayson._Zone`: wall time stays wall time across
  DST (08:06 America/Chicago is 14:06Z in winter, 13:06Z in summer);
  a nonexistent spring-forward time shifts forward by the gap
  (02:30 -> 03:30 local, flagged `shifted_gap`); an ambiguous
  fall-back time fires once at its first occurrence. Zones beyond
  the built-in table need the system IANA database; unknown zones
  are refused, never guessed.
- **Empty by default** — a fresh install has no rows. The synthetic
  seed (13 bots: 5 acked, 5 pending, 3 stale; 3 sample routines)
  loads only on an explicit owner action, is marked synthetic, is
  idempotent, and clears without touching real rows.
- **Proof receipt** — `tracker_receipt` exports counts, states and
  computed nextRuns as JSON with a SHA-256 digest over the canonical
  rows: same state, same digest; any ack/stale/nextRun change moves
  it. The PWA downloads it as `kevoroom-ack-routine-proof.json`.
- **Lesson-quality gate** — per-bot lesson checks ride the same
  receipt. A lesson's verdict is `verified` only when all three
  hold: language checked against a trusted source (RAE / Instituto
  Cervantes), a retrieval drill, and yesterday recall. Anything
  less is `needs-source-verification` with the missing pieces named
  (an untrusted source never verifies, even with drill + recall).
  Worked example in the synthetic seed: a Spanish gloss "Te quedó =
  your turn" is wrong — *te toca* = your turn, *te queda* = you
  have left — and with no source check, drill, or recall the gate
  flags it instead of letting it pass as teaching. The gate records
  evidence flags; it does not itself verify the language.

- **Fleet-health flags** — two Dec 25 2026 failure modes encoded as
  gates in the same receipt:
  - *Routine model*: each routine row carries its model, verified
    per routine. Only `auto:mausbot` passes (`model_verdict:
    verified`); anything else — unset, or a generic/default
    provider chain — is flagged `needs-auto:mausbot`. (One 2AM
    routine run on a generic chain burned all 20 provider keys on
    auth failures; pinning is per routine, never assumed.)
  - *Completion receipts*: receipt or fail. A completion claim is
    `receipted` only with evidence, unchecked items named (or
    explicitly "none"), and tool calls inside the speed budget
    (`max_tool_calls`, default 25). Promise-only claims
    ("I'll execute") with no evidence, evidence-free "Done",
    unnamed unchecked items, and over-budget runs are
    `failed-receipt` with every reason named.

## Surface

Owner-only tools: `tracker_snapshot`, `brief_add`, `brief_ack`,
`brief_resend`, `brief_delete`, `ack_routine_add`,
`ack_routine_set_enabled`, `ack_routine_delete`, `lesson_check_add`,
`lesson_check_delete`, `completion_check_add`,
`completion_check_delete`, `tracker_seed_synthetic`,
`tracker_clear_synthetic`, `tracker_receipt`. PWA: Work group ->
"Brief ACKs & routine proof" (tables, seed/clear, receipt export,
add forms). Tables ride the owner export (`brief_acks`,
`ack_routines`, `lesson_checks`, `completion_checks`).

## Honest limits

- An ack here records that the owner saw/confirmed the bot's
  acknowledgement; the room cannot observe a bot reading its brief
  on another platform. Live fleet ACKs stay UNVERIFIED until each
  bot's ack is recorded from real evidence.
- nextRun is computed proof, not a firing guarantee: no scheduler
  runs these rows, and a routine on another platform can still be
  paused there. The receipt proves the schedule math, not delivery.
