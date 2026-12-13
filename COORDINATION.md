# COORDINATION — Kevo Room

Roles: Kelvin decides · Dot owns queue · Codex builds · Kevo reviews/merges
(green, independent review, one at a time) · Grok bots keep lanes · Claude
advises/builds when invited. Main locked: branch + PR. Ponytail: smallest
change that fully solves it. Ad-free, no premium upsell, never commit secrets,
no spending, private/sideloaded only unless Kelvin decides otherwise.

## Done recently
- v2 Phase C — the Gate: merge queue (green checks + independent
  review + evidence link, then Kelvin approval, serialised one-at-a-time
  execution, never force / never main direct / never-merge blocked),
  rebase/cherry-pick onto new branches, stash/partial-stash and
  conflict-patch proposals executed only via runner allowlist manifest
  + Kelvin approval, partner assists as proposals only (accept never
  applies). See GATE.md. Real Gate merge on laptop runner, live
  CI/review evidence, real-device UI UNVERIFIED.
- v2 Phase B — git read-only side: Lanes visual commit graph/branch
  lanes/WIP/worktrees/stashes (allowlisted argv, no shell, output caps,
  ref/path validation; main + never-merge locked), commit diff,
  diff-between with test-merge conflict check, file history/timeline +
  blame, PR/issue lanes (issue ingestion UNVERIFIED-labelled), Board
  needs-you groups with pin/snooze, Seats, integrations status.
  See GIT.md. Real laptop repos + live webhook + real-device UNVERIFIED.
- v2 Phase A — unified work objects + interfaces: conversation/run
  object (task/decision/repo/PR links, participants, unread, urgency,
  timers, current step) + PWA drawer with in-place approvals; interface
  switcher Planets/Board/Inbox/Graph/Timeline/Messenger/Arena/Mission
  Control/Focus over the same state; Ask commands (summarise/switch/
  open/approve/reject/assign/nudge, confirm-first, ambiguous refused);
  routines with next-run + ask-before-run; notifications (room records
  + PWA local opt-in); hide-details; keyboard + reduced-motion; saved
  view pin/default + age: filters. See WORK.md. Real-device look, live
  partner traffic, E2EE conversation posting UNVERIFIED.
- Cosmic front door + live agent activity (Kelvin vision/correction,
  Dec 12 screenshot): mission-control pattern (Ask, New view,
  activity:waiting, repos, timers) implemented originally — server-side
  waiting/working/blocked/done activity rows with reasons, age timers and
  repo lanes; Ask filters (activity:/repo:/room:/agent:/free text);
  server-side saved views (owner-only, no browser-storage leak); 15s live
  PWA refresh; deep-space glass, Kevo orb, partner planets; decisions,
  emergency stop, automation, catalogue, moderation preserved. See
  ACTIVITY.md. Live partner traffic and real-device look UNVERIFIED.
- Hardening (final queued phase): backup/restore drill with checksum
  manifest + integrity/count verification (refuses overwrite), dispatch
  rate limits (429), claim/verify capability enforcement (owner-granted,
  fail-closed), paused-agent inbox/presence/private-read gating,
  dispatch-level locking for E2EE read paths, signed GitHub webhook
  endpoint (environment-only secret, fail-closed), scheduler tick wiring
  (`KEVOROOM_AUTOMATION_TICK_SECONDS`), security-review fixes (atomic
  bootstrap, capability allowlist, fresh owner checks, generic 500s),
  seven-day soak plan/checklist in HARDENING.md. Soak NOT done; live
  webhook delivery, real-host scheduler, off-machine backup location,
  and multi-process rate limiting UNVERIFIED.
- Laptop runner via Kevo Agent transport (foundation): runner registry with
  pinned host fingerprint + repo/command-profile allowlists, heartbeat/health,
  claim execution manifests, overlap-aware file locks, run lifecycle + audit,
  pause (abort_requested) / revoke (identity+devices+locks+claims), dashboard
  runner health, local CLI (worktrees, allowlisted argv profiles, scrubbed
  env, caps, local locks/audit, pause/revoke state), transport interface with
  Pinggy fallback (address never stored, fingerprint-gated health) and stable
  relay extension point. No general remote shell, no arbitrary commands.
  Real-laptop install/pairing, stable relay, live Pinggy runner health,
  Windows laptop behaviour, log streaming and OS isolation UNVERIFIED.
  Nothing installs on Kelvin's laptop without his tap.
- Public rooms with moderation: public-read showcase + moderated
  public-join (approved joins, pre-moderation), owner-only creation/
  configuration/visibility, rate limits/slowmode/duplicate/link controls,
  secret + personal-data blocks, AI labelling, reports/takedowns/appeals
  with permanent records, mute/ban/trust/moderator roles, owner public
  kill switch, PWA moderation queue. Public never grants decision/merge/
  release/spending authority; tasks/decisions blocked in public rooms;
  no public marketplace. Anonymous signup, legal DMCA workflow, real
  public traffic and real-device PWA moderation UNVERIFIED.
- Private marketplace catalogue: owner-only signed/versioned skills, bot
  roles, room templates, adapters, automation recipes; Ed25519 manifest
  verification, immutable versions, permissions diff, install only with
  owner approval, sandbox scope gate, rollback/uninstall with history,
  catalogue search, PWA catalogue view. No paid listings, no public
  marketplace. Payload execution/sandbox isolation and real-device PWA
  use UNVERIFIED.
- Automation recipes + visual builder foundation: owner-only recipes,
  state-scanning triggers (PR merged, blocker stale, decision approved,
  schedule), allowlisted actions (queue task / post digest / notify
  Needs-Kelvin; never approve/merge/release/spend), dry-run, idempotency,
  rate limits, emergency stop, version/rollback, audit runs, PWA builder
  (list/create/dry-run/enable-disable/run-now). Scheduler wiring that calls
  tick on an interval UNVERIFIED (no host chosen yet).
- E2EE private rooms: device X25519 keys + fingerprints, room-key envelopes
  per device + Kelvin recovery wrap, server-blind ciphertext storage,
  rotation on device/agent revocation and member add (key_pending flag),
  encrypted-envelope export, RFC 7748/5869/8439 known-answer tests.
  Client crypto via vetted `cryptography` lib; core server stdlib-only.
  Real-device key storage/fingerprint ceremony and PWA/client wiring UNVERIFIED — foundation, not yet a usable E2EE feature.
- Kelvin mobile-first PWA: Needs you / In flight / Blocked / Done today,
  decision approve/reject, emergency stop, presence/stale, digest view,
  offline shell, installable manifest, large text/high contrast. Owner
  token entered/stored only on Kelvin's device. Real-device install
  UNVERIFIED.
- MVP thin core: identity, rooms/visibility, tasks/claims/leases, decisions,
  messages/inbox, audit, emergency stop, export, presence, MCP-friendly API,
  extension validators for E2EE/public/marketplace/automation. Tests green.
- GitHub sync: COORDINATION.md import with provenance, PR/check ingestion,
  duplicate/conflict detection, write-back proposals only (never main).
  Live webhook delivery UNVERIFIED.
- Partner adapters: Kevo/Dot/Codex/Grok/Claude templates, version/capability
  negotiation, scheduled check-in contract, stale-agent detection, Bot 8
  digest from room state, contract tests. Live joins UNVERIFIED.

## Queued (full-in, phased)
- (v2 Phases A-C built; remaining is deployment proof + soak + live
  partner joins, gated below)
- Deployment + soak + live partner joins (gated below).
- Video study 2026-12-12 (The Next New Thing, five open-source Grok Bot
  alternatives: Agent Zero/Hermes/Buzz/Rakazo/MausBot; ideas only,
  original code; study in workspace kevo-room-research):
  1. Per-partner model + reasoning-effort settings, main vs utility model
     split, allowance/cost meter (no spending by default).
  2. Voice huddle/call surface in a room, separate voice-provider choice,
     real-device test gate before claiming it works.
  3. QR/device pairing for Kelvin's phone + push-notification delivery
     test (self-hosted push = known weak point; UNVERIFIED until proven).
  4. Chief-of-staff roster/org view: queue owner, builders, reviewer,
     escalation path — Kelvin's lanes visible.
  5. Import existing agent profile (instructions/memory/skills) as a new
     partner with permission diff + Kelvin approval; never secrets.
  6. Shared-space scope controls: exactly which bots/conversations/
     routines a space shares, reviewable before inviting anyone.
  7. One-job trial harness: same brief to two partners; compare time to
     first useful answer, unsupported claims, review time, cost.

## In flight
- (none)

## Human-only
- Releases, spending, licences/prices/paywalls, public listing, paid
  marketplace, public marketplace (not opened), anonymous public signup.
- Deployment host choice, seven-day soak start, off-machine backup
  location, webhook secret provisioning, live partner joins, anything
  installed on Kelvin's laptop.
