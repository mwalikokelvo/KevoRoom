# Hands-free Kevo → Muse loop (User vision, Dec 15, 2026)

"Imagine if Kevo was up and efficient, I would be able to ask it to tell
you what to do and bring you up, we continue building." Said while
driving, after waking late for a journey. This doc is the design +
allocation; slice 1 (deterministic intake parser) lands with it. The
rest is gated queue in COORDINATION.md — nothing here is wired live yet.

## Prompt Pyramid gate

- Outcome: the user, hands-free (driving), says e.g. "Kevo, tell Muse
  to build the next Spanish slice and wake me at 7". AnF Kevo hears it
  locally, splits it (wake stays on-device; the build request becomes a
  gated task in this room), Muse picks it up on check-in, builds under
  the normal rules, and status/results come back to AnF Kevo, which
  reads them aloud. Anything needing the user — release, spending,
  flagged work — is spoken as a one-word decision, never bypassed.
- Check (pass/fail): slice 1 unit tests (`tests/test_hands_free.py`)
  prove the vision sentence splits into an unclaimable gated intake +
  a local wake action, voice approval never applies itself, and
  secret-like text is refused. End-to-end pass (later slice): spoken
  command on the user's device → task visible in the room → partner
  claim → spoken status back, with the laptop under real load and no
  local-model call in the hearing/routing path. Until then UNVERIFIED.
- Research (read Dec 15): this repo's WORK.md (conversations, runs,
  decisions, Ask queue/assign gate), ADAPTERS.md (partner join +
  check-in contract, tokens never in room), GATE.md (merge queue),
  AUTOMATION.md (automation can never approve/merge/release/spend),
  DICTATION.md (AnF already ships local sherpa-onnx ears: VAD, "Kevo"
  keyword spotter, streaming ASR, SHA-pinned models < 100 MB);
  AnF wake/leave-by slice (deterministic instant command, escalation,
  snooze guard, night-before check — built/tested, push blocked on the
  user's go-ahead after an execution-risk flag, wake-from-sleep
  UNVERIFIED); AnF routine local-model calls take minutes under real
  load, so nothing time-critical may wait on the model.
- Interview: direction clear from the user Dec 15. Open taste calls for
  build time, not blockers: wake word vs push-to-talk while driving
  (suggest keyword spotter + steering-wheel-safe single tap fallback),
  and how chatty status read-backs should be (suggest: only blocked /
  done / decision-needed speak unprompted).
- Examples: the vision sentence above; "Kevo, what's happening?" →
  one spoken line per active run; "approve the release" while driving
  → spoken confirmation + one tap on the unlocked phone, then recorded.

## Allocation — who owns what

| Piece | Owner | Why |
|---|---|---|
| Ears (wake word, VAD, ASR), voice out (TTS), alarm/wake/escalation | **AnF local** | Already shipped/built there; must work offline, instantly, with no model in the path. Never forked into other apps. |
| Spoken-command classification (this slice) | **KevoRoom shared core** (`kevoroom/hands_free.py`), run **locally in AnF first**, re-run server-side | Pure, testable, one copy. Local-first is what keeps wake times and refused secret-like text off the wire; the server re-run is defense-in-depth, never the first classifier. |
| Task queue, Prompt Pyramid gate, decisions, runs, status | **KevoRoom** | Already enforced in code (WORK.md, prompting gate, decisions). |
| Building, reviewing, merging | **Muse / partners** via adapter check-in | Existing contract (ADAPTERS.md); holder never blocks; merge only green + independent review, one at a time. |
| Morning loop surfaces | AnFSpanish / AnFBooks later | Thin slices reusing AnF alarm/voice core + room status; no second alarm or queue. |
| Backstop | **Phone** | Phone alarm until wake-from-sleep is device-proven; phone tap/unlock is the owner-confirmation factor for spoken decisions. |

## Flow

1. **Hear** (AnF, on-device): keyword "Kevo" → ASR text. No audio or
   transcript leaves the device except the classified command text the
   user meant for the room.
2. **Split** (deterministic, in AnF before anything is sent): wake/alarm
   parts execute locally at once, are stripped from the command, and
   are confirmed aloud ("Wake set for 7"); secret-like text is refused
   on-device and never transmitted. Only the remaining command text
   goes to the room, which re-runs the same parser and never stores
   local actions or raw refused text (audit log included). Build
   requests land as **Proposed intake** — a spoken sentence is never
   claimable until outcome + check + research + examples are attached
   (by Muse from context, or by asking the user one question at a
   time). Local brain may phrase the read-back; it never routes,
   approves, or gates.
3. **Build** (Muse check-in): claims gated tasks, heartbeats the run,
   posts evidence or UNVERIFIED. Blocked/failed/waiting runs notify.
4. **Speak back** (AnF): `spoken_summary` lines from room state only —
   no invented progress. Unprompted speech only for blocked / done /
   decision-needed; everything else waits for "what's happening?".
5. **Decide** (user): release / spending / flagged work arrives as a
   spoken one-word question. "Approve" by voice creates a decision
   *intent*; it is recorded only with owner confirmation on the device
   (unlocked phone tap or owner token held by AnF). No confirmation,
   no decision — the run stays waiting and says so.

## Security boundaries

- **Who can command whom:** only the owner, through AnF holding the
  owner's room credential, can create tasks/decisions by voice.
  Partners (Muse, Codex, Dot, Grok) can claim gated work and report
  status; no partner can command another partner, approve its own
  work, merge without green + independent review, release, or spend.
  Public rooms grant no decision/merge/release/spending authority
  (unchanged). Automation still can never approve/merge/release/spend.
- **Voice is not identity.** A recording or a passenger saying
  "approve" must not release anything: decision intents need the
  device-side owner confirmation above. Wake/alarm and status queries
  are low-risk and voice-only; task intake is safe because it lands
  unclaimable behind the gate.
- **No secrets in the room:** partner tokens live only in partner-side
  env vars (ADAPTERS.md); the intake parser refuses secret-like text
  before posting, and the room secret scanner remains the backstop.
  Personal memory/notes/vault are never bundled, posted, or spoken
  into tasks.
- **Offline honesty:** if the room is unreachable, AnF queues the
  command text locally, says "saved, will send when connected", and
  still sets the wake. It never claims Muse received work it didn't.

## Slices (gated queue in COORDINATION.md)

1. **Done with this doc:** `kevoroom/hands_free.py` deterministic
   parser + `spoken_summary` + tests. Not wired to server or AnF.
2. Room API wiring: `POST /api/hands_free` (owner credential) →
   intake task / decision intent / status lines; server re-runs the
   parser, strips/never stores local actions, audit log excludes raw
   refused text; a spoken decision binds to a pending decision only
   when the subject matches exactly one — unmatched or ambiguous
   records nothing and asks clarification. Contract tests. No AnF change.
3. AnF wiring: ears transcript → split locally (wake executes) →
   send command text → speak confirmation/status; offline outbox.
   Collides with in-flight AnF voice/wake work — build only after the
   wake slice lands or the user clears it.
4. Muse check-in loop proof: spoken task → gate attached → claim →
   build → spoken result, on the user's device. UNVERIFIED until then.

## UNVERIFIED

Live partner traffic through this loop, real-device ears/TTS while
driving, wake-from-sleep, phone confirmation UX, room reachability
from the road (hosting choice is human-only). Nothing in slice 1
changes any running system.
