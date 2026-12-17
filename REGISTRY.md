# Capability registry + harvest loop

One index of everything learned / queued / built / proven / failed /
rejected across the user's apps, so a study never stays stranded in an old
report. the user's rule: smart allocation at all times (one app vs two,
three or all; shared core once, each app only its slice) and reuse
anything previously found when a good use appears elsewhere.

## Tools (MCP/API, owner writes, active agents read)

- `registry_add` — idempotent upsert by capability. Fields: capability,
  source, status (`learned|queued|built|proven|failed|rejected`),
  evidence, allocation (`AnF|AnFBooks|AnFSpanish|KevoRoom|shared`),
  reuse_candidates, next_action, owner, gate. Prompt Pyramid forever gate: `queued`/`built` require a validated gate spec (outcome/check/research/interview/examples, stored on the entry); `learned` is intake. Evidence is mandatory for
  proven/failed/rejected; not-yet-device-proven work says UNVERIFIED in
  the evidence text. Secret scanner applies.
- `registry_list` — filter by status/app/query, with counts.
- `registry_update` — status/evidence/allocation/next_action/owner/gate.
- `harvest_check` — after a study/PR: candidates are registered as
  `learned` with a per-app verdict owed, near-duplicates flagged instead
  of duplicated; queued/built candidates need their gate in the candidate (batch pre-validated atomically). Reject with evidence, never silently skip.
- `registry_audit` — weekly audit: stranded learned, stale queued,
  missing next_action, duplicates, failures, rejected, counts by
  status/app.
- `add_rule` / `list_rules` — corrections-as-rules: the user's correction
  saved once, applied everywhere.

Seed: `seed/registry.json` in this repo (188 capabilities, 13 rules,
Dec 17 2026; human index in `~/workspace/capability-registry/`).
Every `queued`/`built` entry carries a real Prompt Pyramid gate spec
(outcome/check/research/interview/examples, reconstructed Dec 13 from
each entry's source/evidence record — interview notes cite the User
direction on record, no new interview claimed; where his tap is still
owed the gate scopes the outcome to the authorized slice and names the
boundary). Telegram encrypted backup is `learned`, not `queued`: its
next action is an interview (account + seed files + key custody), so
it is intake until User answers. Apply explicitly as owner —
installs still start empty, nothing auto-seeds:

```sh
python -m kevoroom.seed seed/registry.json \
    --db kevoroom.db --token-file owner-token.txt
```

`kevoroom/seed.py` pre-validates the whole seed (gates, duplicates,
allocation, evidence, secret scan) before writing, then upserts by
normalized name, so re-running is idempotent: same counts, no
duplicates (proven in `tests/test_seed.py`). Failure memory wins over
the snapshot: a capability whose live status/evidence/next_action has
diverged (e.g. marked `failed` after a device test) keeps its live
operational state on re-seed — gate/allocation/reuse still refresh —
and is reported under `preserved`; `--overwrite` replaces live state
with the snapshot only when explicitly requested.

`built` ≠ `proven`. Failure memory is first-class: failures stay
`failed` with evidence and are never re-claimed as working.

Queue unpaused (User, Dec 13, 2026): the AnF 0.1.67 gate is a release
criterion, not a queue blocker — queued capabilities proceed in parallel;
release still only when AnF functions properly and on the user's tap.
Boundaries (no piracy/paywall bypass, vault never bundled, federation and
laptop installs need the user's go-ahead) are unchanged in each gate.

Skydive harvest Dec 15, 2026: registry 100 -> 108 (7 queued gated voice-control slices + 1 rejected cloud-streaming). See SKYDIVE.md.

Three-tier AI harvest Dec 15, 2026: registry 110 -> 114 (4 queued gated:
shared router, FreeLLMAPI BYO-key Tier A/B labels, AnFBooks + AnFSpanish
assistant slices). User: bring up when ready and amazing materialized
idea — trigger criteria in THREE_TIER_AI.md, not a build start.

Capability-max harvest Dec 15, 2026: registry 120 -> 126 (6 queued
gated: workflow sweeps, visual-grounding UI proof, transcribe/spoken
driving briefs, hooks vs polling, artifact queue dashboard,
device-data grounding). See CAPABILITY_MAX.md.

Guard pilot (Dec 15, 2026): KevoRoom first — 25-rule manifest in
`guard/rules.json`, shadow -> warn -> block ladder, catastrophic-only
blocking, CI mirror with PR metrics, 4-file CONTEXT hierarchy.
Rollout queued: AnFSpanish, then AnFBooks, then AnF split
(audit/dedup/prune/context/hooks/metrics). See GUARD.md.

Honest-choice harvest Dec 17, 2026: 49 lessons from four videos,
28 core-built, 20 queued gated, 1 rejected + 31 rejected routes;
0 missed. See HONEST_CHOICE_DEC17.md. UI/device UNVERIFIED.

Design-gate harvest Dec 17, 2026: registry 157 -> 159 (built core +
queued wiring/token/per-app slices). 34 public UI/UX items, 0 missed
of those obtained; independent review caught an omission bypass and a
vacuous own-CSS pass — our CSS fails the gate honestly today. See
DESIGN_GATE.md. Visual/device UNVERIFIED.

Motion harvest Dec 17, 2026: registry 159 -> 162 (built shared core,
queued per-app slices, rejected demo theatre). Nine silent videos,
141 lessons: 136 encoded in core/gate/proof standard, 5 queued, 31
rejected routes, 0 knowingly missed. See MOTION_UI.md. The demos'
own measured failures fail our gate in tests; device feel UNVERIFIED.

Ten-video batch Dec 17, 2026: registry 162 -> 165 (built core +
queued 18 slices + rejected routes). 262 lessons, 50 covered, 180
gaps consolidated into 75 core contracts, 32 rejected; 0 missed
knowingly within visual evidence, audio UNVERIFIED. See
BATCH_DEC17_TEN.md. Device/UI UNVERIFIED.

Privacy-defense batch Dec 17, 2026: registry +3 (170 after #92 landed first) (built
defensive core, queued per-app slices, rejected inference routes;
the 162 in this file was stale by 3 before this round and is fixed
above). Typing-video claim N=1, magnitude unproven, audio
UNVERIFIED; defenses only, surveillance refused in code. 0 knowingly
missed within reviewed material, 13 channels not reviewed in depth.
See PRIVACY_DEFENSE.md. Device UNVERIFIED.

Codunk / monetization-later Dec 17, 2026: registry 170 -> 172 (built
parked gate + rejected locked-in SaaS route). 32 lessons, 24 encoded,
5 note-only, 3 rejected; 0 knowingly missed within video captions +
primary terms/docs. No SaaS, signup or spending; monetization stays
parked until the user's business plan and own platform. See
MONETIZATION_LATER.md.

Token/Host hardening Dec 17, 2026: registry 172 -> 173 (built token
lifecycle + Host/Origin validation, shared slice for the other local
servers). Zero-default rotation grace, hashed id-prefixed tokens,
rebinding/cross-origin refused, no-Origin Bearer partners keep
working. See HARDENING.md. Live partners/laptop/tunnel UNVERIFIED.

Name-check Dec 17, 2026: registry 173 -> 175 (built name-checklist
gate + rejected squatting/impersonation/evasion/purchase automation).
Six current names seeded with dated RDAP/store/trademark evidence;
Kevo highest public risk (KEVO class 9 lock app), AnFSpanish cleanest,
anfbooks.com registrant unknown and flagged. 404/none-found never
clear, UNVERIFIED never passes commercial, counsel only. Not legal
advice; USPTO interactive/WIPO/.io/.org/social UNVERIFIED, UI wiring
UNVERIFIED. See NAME_CHECK.md.

Reel pipeline Dec 17, 2026: registry 175 -> 178 (built local-first
core, queued AnF execution + Spanish caption slice, rejected
installing HyperFrames/video-use/Remotion/Antigravity, unpinned npx
skills and cloud transcription). Plan approved before any cut,
fillers flagged only, preview before final, unlicensed music blocks.
Synthetic FFmpeg render proven once; real speech/device UNVERIFIED.
See REEL_PIPELINE.md.

Always-on / eval harvest Dec 17, 2026: registry 178 -> 182 (built
inbox, DST timers, parked hash-exact approvals, outbox with an
uncertain crash window, independent keep-or-revert verdicts, grounded
turn checks and status honesty; queued server wiring plus AnF wake and
memory vetoes, and AnFBooks/AnFSpanish grounded answers with Spanish
trigger testing; rejected hosted memory, open gateways, unasked
delegate, self-modification without eval and a gate that opens on a
skipped judge). Uploads not exhaustive (33 of 131 titles, no video
watched in full); the reel's self-improvement loop is not in the
studied repo, so ours was built properly. See ALWAYS_ON.md. Fake
clocks only; live partners, channels and a real morning UNVERIFIED.

Incoming requests Dec 17, 2026: registry 185 -> 188 (built verbatim
request queue with deterministic ready/needs-details, follow-up
re-triage, owner queue and hash-exact draft approval on a reserved
outbox path; queued GitHub/email wiring, gated task handoff, export
and retention; rejected auto-replies, guessed kinds, priority scores
and a Telegram adapter on speculation). Uploads not exhaustive (20
reels at summary level, 0 watched in full); the reel shows a local
prototype, a deployed bot UNVERIFIED. See REQUESTS.md. Invented
fixtures only; real requests, adapters and UI UNVERIFIED.
