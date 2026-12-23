# Run replay — agent timeline, local-only recording, shareable blueprint

Dec 23, 2026 slice. Original implementation (`kevoroom/replay.py`),
pattern-inspired by timeline-replay tools in general; no third-party
code, text or dependencies.

## Shape
- **Recording**: append-only event log of one agent run, sealed when done.
  Events sit on entity paths — `agent/<id>`, `task/<id>`, `tool/<name>`,
  `approval/<id>` (deeper segments allowed) — with a closed state set
  (idle/queued/working/waiting/blocked/approved/rejected/done/failed).
- **Two timelines**: monotonic event sequence (order truth) and
  wall-clock ms. Range and cursor queries read on either.
- **State lanes**: per entity, state segments with seq/wall spans.
- **Latest-at**: each entity's most recent state at or before a cursor,
  on either timeline — scrub the run and see what was true then.
- **Reviewer layer**: append-only notes with verdict note/pass/flag,
  pinned to a sequence number; events are never mutated.
- **Blueprint**: shareable layout (entity kinds/depths, states, timeline,
  preset) with no ids, labels or payloads. Import refuses blueprints
  carrying content fields. The **incident preset** focuses
  approval/tool/task lanes in a window around the first
  blocked/failed/rejected event or reviewer flag.
- **Capture**: owner-only snapshot of current non-public room state
  (partners, tasks, pending approvals) as a sealed recording.

## E2EE boundary
Recordings are local-only: there is no export path for event content
(`export_recording` refuses; only blueprints leave), secret-like text
is refused at record time, capture excludes public and E2EE rooms
entirely, and access is creator-or-owner. A blueprint can be shared
with a partner so their room renders the same layout over their own
local recording.

## API (dispatch / MCP tools)
`replay_start`, `replay_record`, `replay_seal`, `replay_list`,
`replay_view` (timeline/start/end/at/prefix/kinds), `replay_note`,
`replay_blueprint`, `replay_apply_blueprint`, `replay_incident`,
`replay_capture`. UI: Run replay panel under Live agent activity —
capture, incident preset, timeline switch, cursor scrub, reviewer
note, blueprint view.

## Honest state
Live partners recording real runs: UNVERIFIED. Proven locally by
`tests/test_replay.py` and seeded screenshots only.
