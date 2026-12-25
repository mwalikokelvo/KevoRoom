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

- **Scholar duty proof** — a greeting alone is not duty done,
  however expensive: one hello burned 20,067 of 49,806 tokens and
  taught nothing. A Scholar check is `duty-done` only with all of:
  the daily lesson, a trusted source (RAE / Instituto Cervantes),
  what changed recorded later, tokens inside the stated budget
  (budget must be stated), and the brief ACK on record. Otherwise
  `not-duty-done` with every gap named — a lesson-free check is
  named `greeting-only (<tokens> tokens, no lesson)` so the cost
  of an empty hello stays visible in the receipt.

- **Intake health** — flagged, never rounded up to healthy. A run
  is `intake-healthy` only with all of: no auth-failure run
  (majority-auth-failure attempts flagged with the count, e.g.
  19/20), a named non-Grok provider path (a stale Grok path is
  flagged by name), a non-empty roundup, a Windows private log
  path (`C:\Users\<user>\...`, never a Public folder or a POSIX
  path), real inbox sources named (synthetic-only does not count),
  a synthetic item routed end-to-end as proof, and model pinned to
  `auto:mausbot`. Every gap is a named reason in the receipt.

- **Builder health** — a builder on a stale brief pasted in chat
  (AnF-Windows / AnF-Admin), wandering, with commands not executing
  and an empty MCP filesystem, is not building: each is a named
  flag. `builder-healthy` requires all of: corrected brief in
  soul/memory (not chat), own worktree repos verified, a synthetic
  feature PR as proof, a command execution receipt, not wandered,
  commands executing, MCP filesystem non-empty.

- **HR health** — unfinished auth, wandering, or no notes is
  flagged. `hr-healthy` requires auth finished, not wandered, a
  notes receipt or an explicit nothing-merged statement, model
  `auto:mausbot`, and batched gh calls recorded at max 4 per batch
  (unrecorded batching and over-max batches both flag).
- **Room service health** — unfinished auth (majority auth
  failures, counted) or no audit is flagged. Healthy requires
  `auto:mausbot` per routine, receipt evidence (receipt-or-fail),
  and a read-only audit that deleted nothing; deletions flag with
  their count.
- **Team prefect roster proof** — claiming to monitor without
  roster proof is flagged (one claim burned 20,127 tokens with no
  roster). Duty requires the full roster — 13 bots with brief ACK
  and routine model verified, missing counts named — a last
  receipt, and tokens inside a stated budget.

## Surface

Owner-only tools: `tracker_snapshot`, `brief_add`, `brief_ack`,
`brief_resend`, `brief_delete`, `ack_routine_add`,
`ack_routine_set_enabled`, `ack_routine_delete`, `lesson_check_add`,
`lesson_check_delete`, `completion_check_add`,
`completion_check_delete`, `scholar_check_add`,
`scholar_check_delete`, `intake_check_add`, `intake_check_delete`,
`builder_check_add`, `builder_check_delete`, `hr_check_add`,
`hr_check_delete`, `room_service_check_add`,
`room_service_check_delete`, `prefect_check_add`,
`prefect_check_delete`, `tracker_seed_synthetic`,
`tracker_clear_synthetic`, `tracker_receipt`. PWA: Work group ->
"Brief ACKs & routine proof" (tables, seed/clear, receipt export,
add forms). Tables ride the owner export (`brief_acks`,
`ack_routines`, `lesson_checks`, `completion_checks`,
`scholar_checks`, `intake_checks`, `builder_checks`, `hr_checks`,
`room_service_checks`, `prefect_checks`).

## Honest limits

- An ack here records that the owner saw/confirmed the bot's
  acknowledgement; the room cannot observe a bot reading its brief
  on another platform. Live fleet ACKs stay UNVERIFIED until each
  bot's ack is recorded from real evidence.
- nextRun is computed proof, not a firing guarantee: no scheduler
  runs these rows, and a routine on another platform can still be
  paused there. The receipt proves the schedule math, not delivery.
