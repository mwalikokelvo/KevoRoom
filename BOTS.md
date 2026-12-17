# Bot creation (Dec 17, 2026)

The user asked for bot creation and said go. Eighteen bot builders were
surveyed first (platform builders, visual workflow tools, agent
frameworks — primary docs first, not exhaustive, nothing copied). The
consistent gaps became the design: most builders test by chatting,
approve a bot rather than an exact version, let a timeout or a bypass
mode wave actions through, store secrets in definitions, and lock the
bot inside their platform. This builds the opposite, original code
only, in the existing room: bots are rows plus a queue, one shared
local model when a runner is wired, no container per bot, no new
dependency (stdlib only).

## What a bot is

A closed form (`kevoroom/bots.py`, "Your bots" in the UI): name, the
finished job, room, trigger (manual, schedule, or a named room event),
typed allowlisted tools, model tier (local first; the `safecore`
tiers), limits, and secret *handles*. There are no code, expression,
or shell nodes and no bypass mode in the code at all. Merge, spend,
deploy, release, and approve are not tools, so no definition and no
injected text can reach them. Original template drafts: Signal brief,
Repo watcher, Missed-call text-back, Study miner. Nothing is seeded; every install starts
empty and no bot is ever on by default.

## The gates, in code

- **Draft → fake test → exact-hash yes → on.** A test runs fake tools
  only through the real call gate, checks caps, proves a secret-like
  call and each injection escape (a tool that does not exist, a smuggled
  yes or flag, another room, altered text-back words) are refused by
  that same code, and judges any candidate calls for exact typed
  arguments — so a gate regression turns the eval red. A red eval
  blocks enabling. Eval and trust bind to version number as well as
  hash: a rollback to an identical definition needs both fresh, and
  its text pre-approval was deleted with the version, never revived. The owner enables
  by naming the exact version hash; a new version is a draft again,
  because the old yes was for the old definition. Imports always land
  as disabled, untested drafts, whatever the file claims.
- **Consequential calls park.** Posting, queueing, and asking go
  through the reserved bot park in `alwayson` (#99; direct `bot.*`
  parking is refused, like request replies) with exact arguments.
  Sending never runs in a general run at all: `message.send` exists
  only as the missed-call text-back, through its guards. Running,
  ticking, and missed calls are owner-only until a runner identity
  exists, so a bot's scopes are never a partner's escalation; partners
  see only their own drafts, and export, logs, and memory are the
  owner's. Emergency stop stops bot work everywhere (create, test,
  tick, heartbeat, run, missed call); stopping and a STOP opt-out
  always work.
  Changed arguments are a different call needing a different yes; an
  expired park is a no, never an auto-reply. Reads execute only
  through executors a caller wires in-process; the server wires none,
  and says so in the log.
- **No self-strengthening.** A bot holds no room identity, so it cannot
  approve, enable, or edit itself, and only the owner edits definitions.
  The one thing a bot may originate is a disabled draft whose tools and
  scopes are a subset of its own. Partners draft only within scopes the
  owner already granted them.
- **Hard caps.** Runs a day, tool calls, tokens, and seconds have code
  ceilings a definition may lower, never raise. Honestly: tokens and
  runner elapsed are runner-reported, capped before anything runs —
  the caps bind an honest runner, and the server also measures and
  logs its own wall time; no runner ships yet. Concurrency is one, a
  crashed run is marked failed rather than running forever, a run
  claims its queued schedule row, and a queued run unclaimed for a
  whole interval expires. The schedule never overlaps and never
  replays a missed backlog. The
  heartbeat is script-only — who is due, no model call. A global kill
  switch (bot-proposed drafts included) and the emergency stop stop
  everything; pausing a bot's one room stops its runs, its tick (clock
  not advanced), and its texts while other rooms continue, and a STOP
  opt-out is honoured through all of it.
- **Secrets by handle.** Secret-like text anywhere in a definition is
  refused with nothing stored. Export is plain JSON carrying handle
  names only; there is no "include secrets" toggle because values were
  never stored. No lock-in: export, import, immutable versions, a
  plain-language capability diff, and non-destructive rollback (the old
  definition returns as a new draft version).
- **One room, memory with provenance.** Room tools require the one
  room named in the approved definition, and every call and memory
  item must name exactly that room; a partner drafts only for rooms
  it belongs to. Each memory item names its source; the owner promotes.
- **Local log, no telemetry.** Each run records the version hash,
  intended / approved / actual calls, and input provenance by hash —
  untrusted room, web, or bot text is data, never instructions, and is
  not stored raw.

- **Trust check, for every bot.** From a sent video's lesson — call
  yourself from another phone, do not answer, see the text arrive:
  prove it on yourself before trusting it on others. Evals are code
  checks; the trust check is the owner running the bot in a sandbox
  with themselves as sole recipient, every call shown exactly in plain
  language, bound to the exact version. Two steps: the preview records
  nothing, and only the owner confirming that exact preview by its
  hash turns it green. Enabling is refused
  without a passing trust check for that hash; a version change means
  a new trust check. The UI shows the state and keeps the on button
  disabled until both are green.

## Missed-call text-back (template and logic only)

An acknowledgement, never an answer: the owner's exact words only, no
placeholders, no model-written or altered text (refused in code), no
promise, price, or time the owner did not write. Each text parks for
the owner, unless the owner pre-approved that exact text for exact
named numbers bound to the version hash — any text or scope change is
a new version, so the old pre-approval no longer matches, and there is
no "everyone" scope, and a new version deletes the pre-approval
outright. Numbers are canonical digits with country code (+1…, 001…,
and 1… are one number; a bare 10-digit number is refused as
ambiguous), so STOP and friends are honoured permanently across bots
and spellings; short codes and automated senders get nothing (no
reply loops); quiet hours run on the server clock in the timezone
string hashed into the definition (a caller cannot name the hour, and
equal quiet hours are invalid). The default, and what the UI sends, is
`local` — the server computer's own clock, daylight saving by the
operating system; `UTC` also works everywhere. Neither needs a
timezone database, which plain Windows does not ship (core is
stdlib-only, no tzdata dependency). An IANA name like
`America/Chicago` is accepted only where that database is present,
and refused in plain words suggesting `local` or `UTC` where it is
not — never silently swapped for another clock; a bot approved with
an IANA name and moved to a computer without the database sends
nothing rather than guessing its quiet hours. A per-number cooldown
and a daily cap apply in code; no marketing lane exists. Its trust check shows the owner the exact text
they themselves would receive.

**No telephony or SMS provider is wired, no real number, no spending,
no deploy** — "queued" sends nothing real. Real SMS needs a provider,
consent law (TCPA and friends, carrier registration), and per-message
cost: an owner decision later, with the caps and opt-outs already in
place before any provider is chosen.

## Reused, not rebuilt

`alwayson` parked approvals and expiry, `core` secret scanner, audit,
settings and emergency stop, `safecore` model tiers, the
draft/disabled and dry-run habits of `automation`, the
data-not-instructions stance of `requests`. Automation recipes stay
the deterministic trigger→action lane; bots are the model-shaped lane
with evals and per-call parking. The Prompt Pyramid and design gates
still govern any task a bot proposes — queueing a task parks for the
owner first, and the task itself must still pass its gate.

## UNVERIFIED

- Live model behaviour: no runner ships here. A run enforces every gate
  on planned calls a runner produced; wiring the local model, its
  speed on the user's laptop, and its judgement are unproven.
- Any real call or text (no provider), consent-law compliance of a
  future provider setup, and real schedule firing over days, partner- or runner-run bots (owner only until a runner identity exists), event triggers
  firing from live room events (the tick covers schedules; events are
  declared and validated, not yet dispatched).
- Real-device judgement of the UI (desktop/mobile screenshots only),
  and any read executor (room/repo/public) — none is wired in the
  server, deliberately, until each is reviewed.
- This is an API-surface guarantee for trusted in-process code, the
  same trust model as the rest of the room — not a sandbox against
  malicious code already running in the process.
