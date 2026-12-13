# Live agent activity views

Kevo Room's front door is an agent mission-control console, modelled on the
pattern in Kelvin's screenshot (Ask, New view, `activity:waiting`, repos,
elapsed timers) and implemented originally over Kevo Room state.

## States

- `waiting` — queued/proposed tasks, Needs Kelvin, In review, pending
  decisions, stale/idle/offline partners. Longest wait first.
- `working` — claimed/in-flight tasks and partners holding a claim.
- `blocked` — blocked tasks and paused partners.
- `done` — verified/done/rejected tasks and revoked partners.

Every row carries a reason, room, repo, agent, timestamp and age timer.
Rows group into repo lanes (falling back to room, then partners).

## Ask

Owner-only `ask` API/MCP method and PWA command bar:

- `activity:waiting|working|blocked|done`
- `repo:AnF`, `room:ops`, `agent:codex`
- free text, combinable: `activity:waiting repo:AnF payment`

## Saved views

`save_view` / `list_views` / `delete_view` are owner-only and stored in the
room database (not browser storage), so views survive devices and never
leak past Forget-token. Saving the same name updates the view.

## Live updates

The PWA refreshes the dashboard every 15 seconds while visible and signed
in, and timers tick with each refresh. This is polling, not push/SSE;
live partner traffic remains UNVERIFIED until partners connect.

## Interfaces

Orbit (partners around the Kevo orb), Mission Control, Inbox (asks first),
Board, and Timeline are switchable front-door interfaces over the same
live activity snapshot. Polling preserves the active Ask/view filter.
