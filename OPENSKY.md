# OpenSky harvest (Dec 16-17, 2026)

Verified from the primary repo `saadkamal/opensky` (GitHub API +
README), no install, no code or text copied; mechanisms only,
original implementation. User direction: mine even the littlest
lesson, build the safe thin slice, queue the rest gated.

## Verified facts

- MIT licence. Created Dec 14, 2026; at check ~3.3k stars / 473
  forks / 84 open issues. Days old with rapid releases (v0.8.0,
  Dec 16, 2026): star count is attention, not trust, and behaviour
  can change under the user between versions.
- Electron, JavaScript. Builds for Windows x64, macOS arm64
  (signed + notarized), Linux x64.
- Many brains behind one surface: ChatGPT via Codex, Gemini Live,
  OpenAI Realtime, OpenRouter and other cloud providers, plus a
  local route (Ollama + Whisper) that works offline. The local
  route is an option, not the default claim: cloud routes stream
  screen and microphone to the provider during a session.
- Ctrl+Space summons it; Esc stops. Before acting it does a
  local-first accessibility lookup of the active window, so many
  targets resolve from the accessibility tree instead of a
  screenshot guess.
- Numbered controls: on-screen controls get number badges and the
  user (or model) picks by number, which removes coordinate
  guessing for the common click. Ambiguous targets are a known
  failure mode of screenshot grounding; numbers make the choice
  explicit and checkable.
- Local workflows: recorded/replayed step sequences kept on the
  machine, so a repeated task need not re-ask a cloud model.
- Approval modes from ask-for-sensitive-actions down to a
  never-ask mode. Changing provider/connection resets the
  approval posture instead of carrying consent across providers.
- A "what leaves this machine" table per provider, and updates
  that ask before downloading. Both are honesty surfaces: the
  user can see the cost of a route before choosing it.

## Risks / rejected here

- Cloud routes stream screen + mic: everything visible/audible in
  the session leaves the machine. Never our default; local first,
  cloud only as an explicit per-task choice (Tier A/B wall stands).
- Never-ask approval mode: rejected. Approval-class actions
  (send/pay/delete/release/spend) always park for the user, and a
  numbered selection always needs explicit approval too.
- Plain-text local workflows: a recorded workflow is a script the
  agent will run later; stored unprotected it is an edit-me attack
  surface. Ours must be owner-only, integrity-checked, and replay
  through the same safety gate as a live command.
- Young, fast-moving project: do not depend on it, do not install
  it on the user's machine, re-verify before trusting any claim.
- Copying code, text, or look: rejected, as always.

## Vs Freefall / Skydive / ours

- Skydive (SKYDIVE.md): cloud-streamed desktop, paid quota, Mac
  only. OpenSky answers with provider choice + a local route, but
  the cloud routes carry the same screen/mic streaming cost.
- Freefall (FREEFALL.md): dry-run/guide/background/drive modes,
  confirm countdown, six clocks. Already built into the pill.
  OpenSky's additions over Freefall are the accessibility-first
  lookup, numbered badges, local workflow replay, approval-mode
  reset on provider change, and the what-leaves table.
- Already ours: pill states and action modes (dry-run default,
  guide never acts, drive explicit + takeover, 30s countdown that
  never auto-approves, kill resets to dry-run), lanes, safety
  check, tier router with the private/public wall, local-first
  privacy, free/ad-free, Prompt Pyramid gate.
- Gap: no numbered selection core, no approval-mode state, no
  rule that consent resets when the provider changes, control
  names had no sharing boundary at all.

## Littlest lessons

- A number is a safer handle than a coordinate: the user can see
  exactly which control was meant before anything acts.
- Ambiguity should remove the badge, not guess: duplicate names
  and overlapping badges are skipped, never silently resolved.
- Consent is per-provider: approval posture and name sharing
  reset on every provider/connection change, including reconnects.
- Names are screen content: control names stay local unless the
  owner opts in; numbers/roles/centres are enough to choose.
- Short expiry (20s) keeps badges tied to the screen the user is
  actually looking at; hide/stop/window-change clears them.
- "What leaves" and "ask before download" are features, not
  fine print; honesty surfaces belong in the UI.
- A first-run test with no account proves the local route before
  any key is pasted.

## Built this slice

`kevoroom/numbered.py` (original code) + pill wiring:
up to 48 numbered controls for one window (name/role/centre),
duplicate names and overlapping badges skipped with reasons,
editable/password/disabled controls excluded, 20s expiry,
selection consumes the list and returns a user-only preview that
always requires explicit approval (reduced mode included; no
never-ask mode exists), hide/stop/window-change/expiry clears,
wrong or expired numbers refused, control names omitted from the
model view unless the owner turns `share_names` on (off by
default), and provider/connection change resets approval to
ask-sensitive + `share_names` off + clears badges. The model
cannot select, change approval/sharing, or trigger the reset.
Kill also clears badges and resets the settings.
UNVERIFIED: real accessibility-tree wiring and badge overlay on a
real device (AnF side), real-window behaviour.

## Allocation

- KevoRoom: this selection/settings core + pill surface (shared).
- AnF: accessibility lookup, badge overlay, voice/typed number
  intake, local workflow store, what-leaves UI; ships its slice.
- AnFBooks/AnFSpanish: no slice; numbered choice could serve
  hands-free list picking later, only if a real need appears.

## Queued gated remainder

Local workflows replay with wait/expect steps (owner-only,
integrity-checked, through the safety gate); pointer-drift
tolerance before acting on a centre; unchanged-screen dedup so
the model is not re-sent identical frames; what-leaves
per-provider table UI; environment-key stripping for child apps
the agent launches; first-run no-account test of the local route.
Each needs its Prompt Pyramid gate and device proof before Done.
Registry 128 -> 130.

## Remainder built (Dec 16-17, 2026)

`kevoroom/desk.py` (original code) + core/server dispatch + Desk UI
section: workflow replay with act/wait/expect steps and
`{{variables}}` (unknown or secret-like variables refused before any
step), dry-run default that plans and never sleeps or acts, live
acting only with an injected executor and an owner-signed (HMAC)
workflow, approval-class steps park for explicit owner approval,
pointer-drift check refuses a moved centre, unchanged-screen dedup
by fingerprint with window/stale/force reasons, what-leaves table
per provider (local/A/B tiers, live-stream warning) in the UI,
environment key stripping for child apps (names only ever
returned), first-run no-account Hello label test, exact local
commands with zero model calls, Esc stop then Esc-again hide, and
an update gate that asks before download, verifies the checksum,
and asks again before restart. Numbered-control actions are now
wired through core/server dispatch too. KevoRoom plans and checks;
live acting, accessibility lookup, and badge overlay stay on the
device side (AnF) and remain UNVERIFIED on a real device.

## Deeper mine (Dec 16-17, 2026)

Verified from README/docs/SECURITY/ROADMAP: accessibility lookup is
local-first (macOS Accessibility, Windows UI Automation, Linux AT-SPI
on X11 at normal scaling; editable/password excluded; map dropped
after the task), supported buttons can be invoked without moving the
pointer, screenshots are on demand except live routes that check for
screen changes about once a second, exact local commands measured at
266 ms for a spoken scroll in their test (generated speech, M3 Max --
their conditions, not ours), label overlay median 7.7 ms, workflows
stored as plain-text templates with wait-for/expect/click re-lookup
and approval for sensitive steps, pointer tolerance presets
(5/10/16 logical px, controller drift follow), update check payload
is version-only with ask-before-download/restart and SHA-512 (Mac
signature too; same-release digest cannot stop a compromised release
account), env keys ending _API_KEY stripped for child apps, primary
display only for screenshots, uncertain native press stops to avoid
double-click, changed-pixel feedback check around the click.

Built original in desk.py: resolve_target (invoke > click-centre >
screenshot-on-demand, ambiguity never guesses), capture_decision
(on-demand default, stream change-gated), provider capability matrix
(capability never overrides Tier A/B), wider exact local grammar
with 15s follow-up window, workflow export/import preview (templates
only, imported = dry-run only, approval steps listed), update
channel (stable default, daily check opt-in, version-only payload),
crash recovery (completed steps never re-act, uncertain step stops),
multi-monitor/DPI point transform, keyboard-only path, hash-chained
redacted audit with verify/replay. Tests 27 in test_desk.py. Audit chain and crash recovery are in-memory API surfaces (persisted: false in responses); durable persistence is queued with the device side, not claimed built.

Queued gated (device side, AnF): real accessibility tree per OS and
native invoke, multi-monitor capture beyond primary, temp-media
cleanup on crash, workflow store with owner-only integrity, changed-
pixel feedback sampling, pointer-tolerance presets in UI. Registry
130 -> 131.
