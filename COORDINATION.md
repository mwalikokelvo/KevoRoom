# COORDINATION — Kevo Room

## Open claim — a holder never blocks (User, Dec 14, 2026)

A queued item held, assigned, paused, or reserved for Codex — or anyone —
does **not** block Grok bot, Kevo, or anyone the user sends. Anyone the user
sends may claim and build any queued item, including one naming another
holder. This supersedes any "holds / assigned / paused / no duplicate
assignee / resume the same task" language below; holder names are a
suggestion, never a lock.

- Claim by moving the item to In flight with your name + date in the same
  PR/commit that starts the work. No permission or handoff needed.
- If the holder is idle or stale, take it. Never report "built nothing
  because X holds it" — build it, or name a real blocker (gate, User-only
  decision, failing proof), never the holder.
- First merged PR wins. Duplicate PRs are closed referencing the winner;
  salvage anything better from the duplicate before closing.
- Unchanged: Prompt Pyramid gate (ungated = Proposed, unclaimable),
  branch + PR, merge only green after independent review, one at a time,
  Ponytail, hazard branches never merge, no secrets, no spending.

Roles: User decides · Dot owns queue · Codex builds · Kevo reviews/merges
(green, independent review, one at a time) · Grok bots keep lanes · Claude
advises/builds when invited. Main locked: branch + PR. Ponytail: smallest
change that fully solves it. Ad-free, no premium upsell, never commit secrets,
no spending, private/sideloaded only unless the user decides otherwise.

## Naming rule

Never write the user's personal name in code, docs, seed data, tests,
commit messages or PR text. Use `user`/`User` for the person
(possessive: the user's), `owner` for the owner role/fixture, and
`Always&Forever` for the brand/full-name form. Display text and docs
only: existing identifiers, keys, URLs, signing and package names are
not renamed (nothing breaks), and the owner username in repo URLs/API
paths and `Kevo` stay as-is.

## Prompt Pyramid forever gate (User, Dec 13, 2026)
Everything passes through this before building — every task, study,
build and PR: outcome + pass/fail check, research-first evidence,
interview when unclear, real examples/taste. No massive prompts or
IMPORTANT/ALL CAPS pressure substitutes. Enforced in code
(`kevoroom/prompting.py`): ungated tasks are intake only (Proposed,
unclaimable/unassignable) until `attach_prompt_gate`; Ask
queue/assign return the interview checklist; registry queued/built
require the gate, harvest batches pre-validate atomically; PR
template + AGENTS.md carry the checklist. See PROMPTING.md.
Queue unpaused (User, Dec 13, 2026, 18:35 PST): AnF 0.1.67 first-run
gate is a release criterion, not a queue blocker. Improvements proceed in
parallel — second-brain compile loop (#375), mini-apps/graph, voice, model
catalog/loader, design, Reel Studio, media library, llamafile portable
lane, Magnitude experiment, teach-back/BYOM/dictation slices below; none
waits for the gate/release and none blocks it unless the user says so.
Release still only when AnF functions properly and on the user's tap.
Boundaries unchanged: no piracy/paywall bypass/copied code, memory/notes/
vault never bundled/committed/synced/shipped, federation needs the user's
explicit go-ahead, nothing installs on his laptop without his tap,
releases/spending/public listing User-only.

Template for every new task/PR:

    Outcome: <finished thing> · Check: <runnable pass/fail>
    Research: <read first, cited> · Interview: <clear note, or
    questions + the user's answers> · Examples: <1-3 real examples>

## Done recently
- Teach-back mode (User video Dec 13, fluency illusion): shared
  deterministic engine `kevoroom/teachback.py` + API + UI section.
  User teaches, app keeps asking on vague/incomplete, gaps listed,
  honest confidence (unaided coverage, not a grade), homework refused.
  QUEUED slices: AnF study notes/slides local (parallel with the
  0.1.67 gate, Dec 13 unpause), AnFBooks after-chapter, AnFSpanish explain in Spanish.
  See TEACHBACK.md. Registry capability + rule 10 added.
- Email alias guard (User video Dec 13): audit found no email signup/
  accounts in KevoRoom (owner-invited only, no anonymous signup, private
  marketplace), AnF, AnFBooks or AnFSpanish — nothing to farm today.
  Built ahead: `kevoroom/email_norm.py` normalize before DB check
  (lowercase; gmail/googlemail strip dots+tag, canonical domain; others
  strip +tag), optional email on register_agent stored normalized with
  unique index, alias duplicate rejected. Phone OTP one-number-one-
  account QUEUED only if money/bonus/referral ever added (no paid SMS).
- Prompt Pyramid forever gate enforced (above): validator + task/
  Ask/registry-harvest/marketplace paths, PR template, AGENTS.md.
  Validator checks shape, not truth — research claims still need
  evidence + independent review; live partner use UNVERIFIED.
- Prompt Pyramid workflow (User video Dec 12): finished thing +
  pass/fail check, research first, interview-me spec, real examples/
  taste; stop massive prompts, IMPORTANT/ALL CAPS, think-hard/
  keep-going; short CLAUDE.md/AGENTS.md. See PROMPTING.md. Registry
  capability + correction rule added; harvest allocated all apps.
- Capability registry + harvest loop (User Dec 12): registry of
  learned/queued/built/proven/failed/rejected capabilities with source,
  evidence (mandatory for proven/failed/rejected, UNVERIFIED marked),
  smart allocation (AnF/AnFBooks/AnFSpanish/KevoRoom/shared),
  reuse candidates, next action, owner; harvest_check after every
  study/PR (per-app verdict or reject with evidence, duplicates
  flagged); weekly registry_audit (stranded/stale/duplicates/failures);
  corrections-as-rules. See REGISTRY.md. Seed: seed/registry.json
  (76 capabilities, 12 rules, Dec 13; every queued/built gated,
  idempotent owner-applied seed via kevoroom/seed.py).
  Weekly audit cadence + PWA registry view UNVERIFIED/queued.
- v2 Phase C — the Gate: merge queue (green checks + independent
  review + evidence link, then User approval, serialised one-at-a-time
  execution, never force / never main direct / never-merge blocked),
  rebase/cherry-pick onto new branches, stash/partial-stash and
  conflict-patch proposals executed only via runner allowlist manifest
  + User approval, partner assists as proposals only (accept never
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
- Cosmic front door + live agent activity (User vision/correction,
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
  Nothing installs on the user's laptop without his tap.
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
  Needs-User; never approve/merge/release/spend), dry-run, idempotency,
  rate limits, emergency stop, version/rollback, audit runs, PWA builder
  (list/create/dry-run/enable-disable/run-now). Scheduler wiring that calls
  tick on an interval UNVERIFIED (no host chosen yet).
- E2EE private rooms: device X25519 keys + fingerprints, room-key envelopes
  per device + User recovery wrap, server-blind ciphertext storage,
  rotation on device/agent revocation and member add (key_pending flag),
  encrypted-envelope export, RFC 7748/5869/8439 known-answer tests.
  Client crypto via vetted `cryptography` lib; core server stdlib-only.
  Real-device key storage/fingerprint ceremony and PWA/client wiring UNVERIFIED — foundation, not yet a usable E2EE feature.
- User mobile-first PWA: Needs you / In flight / Blocked / Done today,
  decision approve/reject, emergency stop, presence/stale, digest view,
  offline shell, installable manifest, large text/high contrast. Owner
  token entered/stored only on the user's device. Real-device install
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

## Queued

Dec. 14, 2026 — rank is the claim order within this repo, subject to the shared three-feature limit. Recheck current main, open PRs and Grok staging before claiming. No UI passes are asserted by this queue-only change.

### 1. Make the next action clear on the queue screen
- Outcome: At 320 px and desktop, show one primary next action for the user in the existing queue UI; secondary actions stay reachable by keyboard.
- Pass/fail: Empty queue makes no suggestion to grab ungated work and changes no role permissions.
- Research: THREE-VIDEOS-DEC13-STUDY / existing clear-CTA allocation; README mobile view and Prompt Pyramid checks; [W3C Reflow](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html). Reuse existing queue controls rather than redesigning Cosmic front door.
- Interview: No interview needed: Reversible action hierarchy in established interface; no deployment or access changes.
- Real example/taste: the user's calm deep green/gold; synthetic queue with one decision, one active build, one completed item.

### 2. Export a copyable prompt card from an existing gated study
- Outcome: From one existing gated capability/study, copy its five-line brief with clearly marked placeholders.
- Pass/fail: Ungated records cannot export a claimable task; copy must not assign, transmit or publish anything.
- Research: December Mark Adams format harvest and Prompting.py / registry gate; [MDN Clipboard writeText](https://developer.mozilla.org/en-US/docs/Web/API/Clipboard/writeText), use permission-safe fallback.
- Interview: No interview needed: Only formats existing data, not a new library or harvesting pipeline; no permission change.
- Real example/taste: Use the teach-back study as a synthetic card, with clear [story] placeholder and no personal notes.

### 3. Compare two partner trial reports without running a job
- Outcome: A small owner-only comparison displays first useful response time, unsupported claims, and review minutes side by side from manually supplied results.
- Pass/fail: Missing metric shows Not recorded, not zero; no agent run or external calls.
- Research: Next New Thing video harvest’s trial harness; reuse existing unified run records or use read-only fixtures; [W3C table guidance](https://www.w3.org/WAI/tutorials/tables/) for comparison.
- Interview: No interview needed: Display-only first slice, no billing, model selection, execution or permissions changes.
- Real example/taste: Same accent-hint brief in two synthetic walk-throughs; emphasis on evidence, not winner styling.

### 4. Hands-free Kevo room API wiring (User vision, Dec. 15)
- Outcome: `POST /api/hands_free` (owner credential only) accepts one spoken-command text, classifies it with `kevoroom/hands_free.py` (slice 1, landed with HANDS_FREE_KEVO.md), and routes it: build request → Proposed intake task (unclaimable until gate attached), decision intent → pending decision that records nothing without device owner confirmation, status query → spoken-summary lines from room state. Audit-logged.
- Pass/fail: contract tests — ungated spoken task cannot be claimed; voice approve without owner confirmation changes no decision; a spoken subject binds to a pending decision only on an exact single match (unmatched/ambiguous records nothing, asks clarification); secret-like text refused and never stored, audit log excludes raw refused text and local actions (AnF classifies locally first, server re-runs as defense-in-depth); status lines match room state.
- Research: HANDS_FREE_KEVO.md (allocation, security boundaries); WORK.md decisions/runs; ADAPTERS.md token rules.
- Interview: Direction clear Dec. 15; chatty-vs-quiet read-back is a build-time taste call.
- Real example/taste: "Kevo, tell Muse to build the next Spanish slice and wake me at 7" while driving.

### 5. AnF hands-free wiring (after wake slice lands)
- Outcome: AnF ears transcript splits locally — wake/alarm executes on-device at once, command text goes to the room API, confirmation/status spoken back; offline outbox with honest "saved, will send" reply.
- Pass/fail: device proof under real load, no local-model call in hearing/routing path; room unreachable still sets wake and never claims delivery.
- Research: HANDS_FREE_KEVO.md; DICTATION.md ears audit; AnF wake/leave-by slice (push blocked on user go-ahead — do not build on it until it lands or the user clears it).
- Interview: Wake word vs single-tap while driving — ask at build time.
- Real example/taste: User driving, hands on wheel, one sentence starts a build and sets tomorrow's wake.

### 6. Hands-free loop proof with Muse check-in
- Outcome: One real spoken task travels the whole loop — intake, gate attached, claim, build, evidence, spoken result — and one spoken decision is confirmed on the phone.
- Pass/fail: Room records + PR evidence + user hears the result; anything unproven stays UNVERIFIED, no release/spending by voice alone.
- Research: ADAPTERS.md check-in contract; GATE.md merge queue.
- Interview: Pick the first real task with the user.
- Real example/taste: Next Spanish slice requested from the road, result read aloud at the next stop.

### Capacity and review notes (Dec. 14)

#37 removes the release as a queue blocker; the 0.1.67 release itself still needs laptop proof and the user's tap. Teach-back core is done in #31. Do not build another engine or mark any app slice shipped from that allocation note. Reuse the existing registry and queue; the ranked list below is for a small UI and review-support slice, not expanded hosting or automatic agent execution. No local dictation execution, deployment choice, or live joins from this queue.

## Proposed — legacy queue intake (not claimable without a complete gate)

Preserve the existing records and their dependencies. Only fully gated tasks are claimable; the 0.1.67 release gate does not block otherwise ready improvements.
- YouTube music + Telegram storage (User Dec 13; study
  YOUTUBE_TELEGRAM.md): YouTube ripping rejected (ToS/no piracy);
  queue AnF visible embed lane, CC/owned files into Navidrome.
  Telegram verdict: encrypted backup copy only (private channel,
  ≤2 GB free, encrypt before upload, manifest + restore drill);
  primary streaming rejected (no Navidrome backend, cloud chats
  not E2EE, account-loss risk). Gate in study file.
- Local dictation (User video Dec 13; free local Mac dictation vs
  $15–20/mo cloud uploads; ideas only, original): hold-to-talk in AnF,
  on-device STT, filler cleanup, type into focused app, offline.
  Audit: AnF already has sherpa-onnx ears (VAD + keyword + streaming
  zipformer ASR int8, SHA-pinned models <100 MB) and Windows SendInput
  (media keys only); gaps = dictation mode, hotkey, cleanup, typing,
  UI. Shared core cleanup; slices AnFSpanish speaking, AnFBooks notes.
  Cloud dictation/recordings rejected. Gate, honest RAM/accent limits,
  screenshot-proof check in DICTATION.md. Build in AnF pending User
  go-ahead after Dec 13 clone execution-risk flag; UNVERIFIED until
  laptop proof. Proceeds in parallel with AnF 0.1.67 (Dec 13 unpause).
- Instagram study 2026-12-12 (@markadamsaz, Mark Adams AZ; AI tips
  short videos + markadamsaz.com prompt library; ideas only, original
  prompts/content, affiliate/paid-tool claims re-verify before use):
  1. Prompt/recipe library: every study/video ships a copy-paste prompt
     page with highlighted swap-ins (KevoRoom + shared; AnF shelf).
  2. Free-stack catalogue: paid tool -> free/local alternative with
     checked date, setup effort, limits (shared registry; KevoRoom hub,
     AnF/AnFBooks/AnFSpanish only their slices e.g. Kokoro voice test).
  3. Interview-to-build-plan: review, 10 plain questions one at a time,
     Version 1 vs Later confirm (AnF onboarding + KevoRoom Ask).
  4. Live task dashboard + desktop audio notification for long runs
     (KevoRoom + AnF; not consumer reading apps).
  Harvest: AnFBooks/AnFSpanish no direct fit beyond voice/read-aloud
  free-alternative tests; profile stats/bio UNVERIFIED (no linked IG).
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
  3. QR/device pairing for the user's phone + push-notification delivery
     test (self-hosted push = known weak point; UNVERIFIED until proven).
  4. Chief-of-staff roster/org view: queue owner, builders, reviewer,
     escalation path — the user's lanes visible.
  5. Import existing agent profile (instructions/memory/skills) as a new
     partner with permission diff + User approval; never secrets.
  6. Shared-space scope controls: exactly which bots/conversations/
     routines a space shares, reviewable before inviting anyone.
  7. One-job trial harness: same brief to two partners; compare time to
     first useful answer, unsupported claims, review time, cost.
- Video study 2026-12-12 ("Stop Building AI Agents. One Folder Helped Me
  Make $753,000 in 3 Months", Clief Notes / Skool, ICM Architect; folder
  architecture, AGENTS.md deterministic injection, model navigates
  prompts, Unix directories, multiplayer folders via Drive/OneDrive/zip
  permissions, Gmail MCP human-in-loop, encode opinion, Engelbart
  augmentation; ideas only, original code, no ICM code/templates copied):
  Framing: the folder is the agent workspace and the human stays the
  author — augment User, do not replace his judgment.
  1. Folder-as-agent workspace template: one portable folder per
     room/partner (`AGENTS.md`, `context/`, `skills/`, `memory/`,
     `outputs/`, permissions manifest) that any partner/model can pick
     up unchanged — no partner-specific lock-in, plain files first,
     KevoRoom state stays the source of truth for tasks/decisions.
     Each install/folder starts empty; the user's own memory/notes are
     never bundled into a template.
  2. Deterministic context injection + navigation map: `AGENTS.md`
     (or room equivalent) is injected the same way every run, with a
     small map/index the model navigates to pull only the prompt/context
     slices a task needs, instead of brittle hard-coded pipelines or
     stuffing the whole folder into context. Injection must be
     inspectable: show exactly what was injected, from which files.
  3. Multiplayer folder sync/permissions/export: share a workspace
     folder with per-person/per-partner read/write scopes, export/import
     as a plain zip, and optional sync via the user's own Drive/OneDrive
     (their account, their permissions — no KevoRoom cloud holding
     plaintext, no spending). Permission diff + User approval before
     any share widens; revoking a share is one action and audited.
     Secrets never live in shared folders: credential files are
     excluded from sync/export by default and blocked on import.
  4. Human-in-loop email/action drafts from folder context: a partner
     reads the folder context and drafts the email/action (Gmail MCP
     style), User approves/edits before anything sends — drafts only,
     never auto-send, never approve/merge/release/spend from a draft.
     Draft shows which context files it used.
  5. Opinion/voice profile encoding: the user's stance, taste and voice
     as an editable profile file in the folder (what he would argue,
     how he writes, what he refuses), applied to drafts/reviews so
     partners sound like an extension of him, not generic. Profile is
     his to edit; partners propose changes, never silently rewrite it.
  6. Folder health/lint: check a workspace folder for stale context,
     broken links in the navigation map, oversized context files,
     missing permissions manifest, secrets accidentally present, and
     memory/outputs that contradict current decisions — report first,
     fix only with approval. Stale context is flagged with its age,
     never silently trusted.
  Boundaries for all six: private/sideloaded only, no public stores,
  no spending, no paywall/premium upsell, no copied ICM/Clief code or
  templates (ideas only, original implementation), no secrets in
  folders, public rooms never gain folder write access by default.

- Toolbox study 2026-12-12 (delphitools / delphi.tools; indie browser
  tools catalogue, 92 tools in README across Audio & Video, Calculators,
  Colour, Dev Tools, Images & Assets, Other, PDF, Print, Social Media,
  Typography & Text, plus live-site flagships Substrata/Errata/Schemata;
  free, no logins/paywalls/data collection, local-only processing,
  0BSD for project code with third-party/artwork/model carve-outs;
  ideas only, original code/art, no copied code despite permissive
  licence, no runtime CDN/model fetches in our build):
  1. Local-first Tools hub in Kevo Room + AnF: searchable catalogue,
     categories, greatest-hits shelf, favourites/recents (device-only),
     every tool offline/private, files never uploaded, clear
     input -> preview -> download flow, batch where safe.
  2. Colour/typography pack: colour converter, palette
     generator/extractor, contrast checker (WCAG), colour-blindness
     simulator, gradient/harmony, line-height/typography calculators,
     word counter, text diff, large type — serves AnF/AnFBooks/
     AnFSpanish UI + reading work directly.
  3. Image pack: compressor, converter/resize, metadata stripper
     (EXIF/GPS), favicon generator, background remover (local model
     only if free/offline proven, else UNVERIFIED), clipper/stitcher/
     splitter, SVG optimiser, paste-image.
  4. Audio/video pack: trimmer, extractor, normaliser, waveform,
     frame extractor, subtitle converter/studio, auto-subtitle via
     local ears only, video-to-GIF/compressor with size target.
  5. PDF/document pack: images-to-PDF, organiser/rotate/crop,
     page numbers, compressor, preflight, redact/sign/forms only with
     User approval surface; document converter Markdown/HTML/EPUB.
  6. Dev pack: JSON formatter, JWT decoder (decode only, warn never
     paste secrets), regex tester, cron builder, UUID, encoding/base
     converter, HTTP status reference, meta-tag generator.
  7. Social/QR pack: QR/barcode generator, social cropper, matte
     generator, watermarker, seamless-scroll; print imposer/zine
     for parish/retreat handouts.
  8. Workflows/experiments shelf: chain tools (e.g. strip metadata ->
     compress -> matte -> QR), saved recipes owner-only, dry-run,
     emergency stop; experiments clearly labelled, never on by default
     in a way that uploads or spends.
  Boundaries: private/sideloaded, no spending, no ads/premium, no
  uploads/analytics, no secrets pasted into tools (warn + local-only),
  heavy WASM/model tools gated by size/offline proof on User
  laptop/phone before claiming they work.

- Toolbox allocation (User: be smart, one/two/three/all apps):
  Kevo Room = full Tools hub/catalogue + dev pack only here
  (JSON/JWT-decode-only/regex/cron/UUID/encoding/HTTP/meta),
  workflows/recipes chaining, print/social/QR for parish sharing,
  screen/video demos. Shared core library (colour maths, text
  stats/diff, image primitives, subtitle parse, PDF page ops, QR,
  catalogue/recipe schema) reused by AnF/AnFBooks/AnFSpanish, each
  shipping only its slice. Matrix: workspace
  kevo-room-research/TOOLBOX-ALLOCATION.md. No app carries all 92.

- Four-videos harvest (User Dec 12, 2026; ideas only, original
  code/content, registry now 44 capabilities, audit clean):
  1. Pocket Vault offline library (pocketvaultoffline.com): dashboard,
     first-30-minutes, ~145 gov manuals, 13k how-to, 1017 health,
     worksheets/maps/radio/converter, Core 3GB / full ~89GB USB packs.
     Allocate AnF+AnFBooks+shared: offline pack manifest with
     public-domain/CC provenance+licence+date per item, medical
     disclaimer + emergency-first card, small core pack first, USB
     export. Spanish slice: emergency phrases pack. KevoRoom: pack
     catalogue/SHA only. No copied Pocket Vault content; vendor
     counts UNVERIFIED; phones unsupported there.
  2. Magnitude (magnitudedev/magnitude, Apache-2.0): tiered MoE
     expert streaming GPU/RAM/SSD, machine profiling, harness
     connect. Allocate AnF+KevoRoom experiment in parallel with the 0.1.67 gate (Dec 13 unpause);
     video demo was 64GB M4 Max, User laptop fit UNVERIFIED,
     not a release blocker; User tap before any laptop install.
  3. sansser free repos: Stirling-PDF -> AnFBooks/KevoRoom PDF slice;
     Immich -> AnF local photo-library ideas (AGPL, ideas only);
     Win11Debloat -> catalogue only, never run on User laptop
     without explicit approval + restore point. REJECTED: SpotX/
     SmartTube ad/paywall bypass, yt-dlp copyrighted downloading
     (owned/licensed media only).
  4. Extensa duplicate: already studied/rejected for User laptop,
     no new queue.

- Three-videos harvest (User Dec 13, 2026; study:
  workspace kevo-room-research/THREE-VIDEOS-DEC13-STUDY.md):
  1. Website signs: clear-CTA audit QUEUED shared (one primary
     action/screen, screenshot pass/fail, AnFSpanish web + KevoRoom
     front door first); local help + human handoff QUEUED slice
     (offline FAQ, handoff to apps email; no third-party chat
     embed); SEO rejected private apps, AnFSpanish web basics only
     if the user wants discoverability (interview first).
  2. Prompt Pyramid video: already implemented as forever gate
     Dec 13 all repos + Grok/Dot/bots paste; no new queue, bot
     compliance UNVERIFIED until next runs.
  3. Local AI hosting: Ollama-vs-llama.cpp same-4B residency/latency
     test QUEUED AnF in parallel with the 0.1.67 gate (Dec 13 unpause), no laptop
     install without User tap; 7B-in-8GB claim does not fit real
     load history. REJECTED: Open WebUI dependency, ComfyUI/Flux/LTX
     on integrated graphics, Beowulf cluster (one laptop),
     Hetzner/Modal/RunPod paid cloud (no spending). Abliterated
     models: no new queue, heretic 9B escalation already shipped
     path, licence/safety/residency proof before any swap.

- Firefox-media harvest (User Dec 13, 2026; study FIREFOX_MEDIA.md,
  workspace kevo-room-research/FIREFOX-MEDIA-STUDY.md; ideas only, no
  Firefox MPL code, no SmartTube extraction, no YouTube ad-block/
  background bypass): audit via gh api — AnF already has MediaSession+
  handlers, standby prefetch, crossfade handoff, resume positions,
  island mini pill; gaps setPositionState, stall backoff/range-resume,
  PiP, device lock-screen proof UNVERIFIED. AnFBooks has prepared-chunk
  queue + listening checkpoint, Android private MediaSession service;
  gaps web MediaSession, prev/next passage, island (smaller/dismiss/
  auto-minimize requested separately, referenced not duplicated).
  QUEUED gated: 1) shared seamless-playback core (dual-slot prebuffer,
  MediaSession+media keys, resume, retry/backoff/range-resume);
  2) AnF slice (position state, stall recovery, honest gapless label,
  PiP visible own video only); 3) AnFBooks island + privacy-safe
  MediaSession; 4) tracker-free own playback (zero third-party trackers,
  partitioned storage, sandboxed embeds); 5) honest VPN status indicator
  (detect/display user's VPN only, never claim protection, no fake
  tunnel). REJECTED: ad-block/background bypass, extraction, fake VPN,
  copied code, WebAudio full-decode default on 8GB. AnFSpanish reuse
  later (listening drills); KevoRoom queue only, no player. Does not
  wait for AnF 0.1.67 (Dec 13 unpause).

- Brave harvest (User Dec 13, 2026; study BRAVE.md, workspace
  kevo-room-research/BRAVE-STUDY.md; mechanisms only, no copied code):
  Shields layered blocking, farbling per-session/per-site noise,
  private/Tor honest tiers, paid VPN confirms detect-only, Playlist UX
  minus extraction, Speedreader pre-render extraction, Leo BYOM direct
  local endpoint. QUEUED gated: 1) clean-link tracking-param stripper
  (shared); 2) per-source privacy panel + clear data (AnF); 3) private
  session no history (AnFBooks+AnFSpanish); 4) article import no page JS
  (AnFBooks); 5) BYOM honesty labels + context chips (AnF, parallel with 0.1.67 gate);
  6) Playlist UX owned/CC queue (AnF). REJECTED: YouTube ad-block/
  background/extraction, Rewards/BAT/crypto, Tor clone, farbling engine
  (no engine control), paid/fake VPN. Registry 74, audit clean.

- AgenticSkills harvest (User Dec 14, 2026; study AGENTIC_SKILLS.md):
  ADOPTED Unslop-adapted UI gate (CC BY credit, scripts excluded);
  QUEUED gated Chrome DevTools MCP pinned/isolated partner proof,
  ui-skills a11y/DESIGN.md/improve-ui cherry-pick, superpowers
  debugging/verification cherry-pick; LEARNED Context7/find-skills
  manual/treg concepts/OpenRouter reference (key decisions owed);
  REJECTED OpenBrowser, 21st code pulls, treg adoption, go-agent,
  superpowers wholesale, find-skills autonomy. Registry 86.

- OpenJarvis harvest (User Dec 15, 2026; study OPENJARVIS.md, workspace
  openjarvis-study/REPORT.md; mechanisms only, no install/code copied):
  Apache-2.0 local-agent stack duplicates much of AnF Kevo and its
  Python+Ollama+9b presets fit 8.3 GB RAM no better. QUEUED gated:
  1) morning digest preset local-TTS; 2) per-call cost/energy/latency
  dashboard local-only; 3) doctor/data-boundary scan UI; 4) scheduler
  SQLite pause/resume/logs; 5) hardware-tier init presets; 6) guardrails
  secret/PII pre/post; 7) trace energy/latency into .learn. REJECTED:
  curl|bash install, cloud TTS default, leaderboard/giveaway, PostHog,
  bulk skill import, SendBlue/ngrok, CodeAct shell default, unbenchmarked
  Ollama swap. Registry 96.

- Corrections-mining harvest (User Dec 15, 2026; OPENJARVIS.md addendum,
  workspace openjarvis-study/REPORT.md): Jev/TypeSafe typed decision
  model + flag-then-mine workflow studied; ours stronger on promotion/
  privacy, weaker on counts/quotes mining. QUEUED gated: 1) local
  corrections-mining loop, 3+ threshold, quotes private/local never
  committed; 2) instruction compiler <1500 chars draft for user approval;
  3) silent pre-answer checklist, no extra model call on 8 GB. REJECTED:
  private history to Jev by default (consent+redaction only). Registry 100.

- Skydive vision harvest (User Dec 15, 2026; study SKYDIVE.md,
  workspace skydive-study/REPORT.md; mechanisms only): voice-first
  computer control is the AnF Kevo vision. Skydive Mac-only, $100+/mo,
  shared weekly quota burns while listening, cloud desktop streaming.
  QUEUED gated in order: 1) listening pill/status + kill switch;
  2) voice calendar/email confirm-before-send; 3) hands-free driving
  mode + KevoRoom handoff; 4) screenshot/record attach; 5) camera-to-
  list local OCR; 6) app-control allowlist + audit; 7) explicit confirm
  gesture. REJECTED: always-stream cloud desktop, paid listening
  quota, acting without confirm. Registry 108.

## In flight
- (none)

## Human-only
- Releases, spending, licences/prices/paywalls, public listing, paid
  marketplace, public marketplace (not opened), anonymous public signup.
- Deployment host choice, seven-day soak start, off-machine backup
  location, webhook secret provisioning, live partner joins, anything
  installed on the user's laptop.

## Guard pilot + rollout queue (Dec 15, 2026)
- KevoRoom pilot: `guard/` 25-rule manifest, shadow-first, catastrophic-
  only blocking (secrets/name/unsafe models/wildcard bind/scripted
  release/direct main), deterministic whitespace autofix, reversible
  `core.hooksPath` installer, CI mirror + PR metrics, 4-file CONTEXT
  hierarchy. See GUARD.md. No release.
- Rollout queue after pilot metrics prove out: 1) AnFSpanish,
  2) AnFBooks (voice-pack/model rules first-class), 3) AnF split into
  audit/dedup/prune/context/hooks/metrics PRs. Each shadow-first;
  promotion to blocking needs clean metrics + user approval.
