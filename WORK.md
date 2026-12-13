# Unified work objects + interfaces (v2 Phase A)

Original implementation. Study ideas only — no third-party code, art,
text, or interface skins. Private/free; v1 data/API preserved (additive
tables/columns only, migration is `CREATE TABLE IF NOT EXISTS` + additive
`saved_views.pinned/is_default`).

## Conversation / run object (`kevoroom/work.py`)
- One conversation links room + optional task + optional decision +
  repo + PR ref (`owner/repo#123`), with participants (room members +
  owner), messages, unread state, archive.
- Runs attach to a conversation: partner, status
  (working/waiting/blocked/done/failed), current step, heartbeat.
  Blocked/failed/waiting runs notify Kelvin.
- Urgency is computed, never asserted: needs-Kelvin (pending decision /
  Needs Kelvin task) → blocked → review/waiting → unread → working →
  queued → done, with waiting timers and a next action.
- Public rooms never hold conversations. E2EE rooms: conversation
  messages are envelope-only and server-blind (same envelope validation
  + replay guard as room messages); titles/participants/timing are
  metadata, as with E2EE rooms generally.
- Drawer in the PWA: messages, participants, evidence, current step,
  in-place decision approve/reject, post, mark-read. E2EE drawer is
  read-only in this PWA (no plaintext posting; key-holding client posts
  envelopes) — stated in the UI, not hidden.

## Interfaces over the same state
Planets (orbit + conversation moons), Board (urgency columns), Inbox,
Graph (partner→conversation SVG), Timeline, Messenger, Arena (partner
load), Mission Control (counts/routines/notifications), Focus (single
most-urgent item). Switching changes presentation only. Keyboard:
1–9 switch, `/` Ask, j/k move, Enter opens, Esc closes (dialog).
Reduced-motion media query honoured; hide-details toggle hides
metadata/evidence for screen-sharing.

## Ask commands
Filters unchanged (`activity:waiting repo:AnF room:ops agent:codex
age:>20m kind:task`). Owner commands: `summarise waiting`,
`switch <interface>`, `open <text>`, `approve|reject <decision>`,
`queue <task>`, `assign <task> to <partner>`, `nudge <partner>`. Queue/assign enforce the Prompt Pyramid forever gate: an ungated task returns `needs_gate` + interview questions and changes nothing until a valid gate spec is supplied (PROMPTING.md). Consequential verbs
preview first and act only on confirm; ambiguous targets are refused;
assign never steals a live lease. Summary is computed from state — no
fake model answers. Saved views gain pin/default.

## Routines + notifications
Owner routines (15 min–7 days) with next-run; scheduler tick runs due
routines once and advances next-run (no burst catch-up). Ask-before-run
creates a decision + conversation, never work. Direct routines queue a
task + conversation and notify the partner. Routines can never approve,
merge, release, or spend. Notifications are room records (decision
requested, run blocked/failed/waiting, routine, assigned, nudge) in
dashboard + inbox; PWA local notifications (this device only, opt-in)
fire when the Needs-you count rises. No push service, no spending.

UNVERIFIED: real-device PWA drawer/notifications, live partner traffic
creating conversations/runs, E2EE conversation posting from a real
key-holding client.
