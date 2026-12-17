# Motion UI — carry, settle, make room

Dec 17, 2026. Nine silent videos studied frame by frame (an eight-part
motion-words series plus its opener; the morph clip was one already
known, counted once). No audio existed. Principles only: no look,
layout, palette, copy or assets copied, and the demos were measured,
not admired — they fail our own gate in ways now pinned by tests:

- success green with white text measured **3.38:1** (AA needs 4.5);
- the morphing sole control shrank to **34–36px** (floor 44);
- a seven-row stagger totalled **~700ms** (budget 600);
- the morph delivered a readable outcome **~1.1s later** than the
  plain text swap it was framed as beating, check held ~550ms;
- a list header still said six tasks after two removals. The
  animation was polished; the data was not.

That last one is the whole lesson: **motion is a layer over finished
state.** Data commits instantly, counts are correct in the same beat,
input never waits, and no animation is the only carrier of meaning.

## Why this shape

The repo is Python contracts plus a static PWA, so the shared core is
both, once: `kevoroom/motion_ui.py` (pure state machines, caller
passes the clock, so everything is testable without sleeping) and
`static/motion.js` + `static/motion.css` mirroring it in the browser.
Tests fail if tokens drift between the two. It extends the #88
vocabulary (unverified checkmark refused) and the #89 design gate;
there is no second motion system and no motion library. Wired today
only where honest: the room's Refresh gets an aria-busy marker and
duplicate-submit block, with **no success claim**, because `load()`
reports its own outcome. Everything else is a component the per-app
slices adopt; device feel is UNVERIFIED.

## The vocabulary (one word, one line, one contract)

| # | Term | Contract |
|---|---|---|
| 1 | settle | Gesture things come to rest with physics: stiffness 400, zeta 0.7, serious 1.0, small controls 0.85; interruptible, settle time not duration |
| 2 | carry | One visual hero becomes the thing opened, 400ms out / 300ms back, exact cell and scroll restored; contract + fallbacks, pilot queued |
| 3 | make room | Siblings slide (FLIP, transform only), count correct in-beat, undo real, remote rows behind a pill |
| 4 | async button | Label always readable, 44px always, duplicates blocked in code, cancel past 3s, morph only after 600ms of real work, success only verified, words immediately |
| 5 | rolling number | Changed digits only, tabular, direction = sign, 250–500ms clamp, final announced once; never clocks, playback or streaming |
| 6 | stagger | 40ms apart, first 8, total at most 600ms, first paint only, no blur, interactive immediately |
| 7 | exit | 150ms, faster than entry, committed at the click, pointer/focus off at start, focus home, interruptible |
| 8 | reduced motion | OS first, low power reuses the path, crossfade replaces rather than deletes, finishes sooner |
| 9 | beat | 400ms confirmation that is also the undo window; zero in bulk |
| 10 | sequence | Cause then effect, one hero at a time, data never shown later than it was ready |

Tokens: press 80 · exit 150 · fade 160 · crossfade 180 · enter 220 ·
reflow 240 · morph 280/320 · check-hold at most 300 · roll 350
(clamped 250–500) · beat/hero 400 · hero back 300 · stagger 40 × 8 ·
rise 6px · scale .97 · transform + opacity only. Nothing routine
over 500ms. Restraint is why motion is legible: one primary (#89),
one hero, chrome still, and one spring family across surfaces.

Deliberate departures from the demos, in code: the morph settles its
spinner **beside** the words instead of eating them; outcome words
land with the result (time-to-readable 0, gate ceiling 400ms), not
after a check-hold; a streak loss fades plainly instead of rolling
down dramatically; archive is neutral, not destructive red; a toggle
whose write fails springs back with a message.

## Design gate additions

`design_gate.check_motion_proof`: every entry has an exit, a question
it answers and a reduced replacement; reduced-motion proof with the
setting actually on; A/B same fixture, one variable; action run
twice; cancel path and real cursor shown (never occluding the thing
shown); muted-legible; final state held readable (~1s in clips, reset
by fade, never a reverse roll); hit area during animation; total
stagger; AA state tokens; time-to-readable-outcome; and a
post-animation state assertion — expected counts equal observed, or
the proof fails however pretty the film. Problems name the failure
plainly; "needs polish" is not a verdict. Numbers in specs end
arguments; vibes do not.

## Accounting — 141 lessons, 0 knowingly missed

Lesson IDs are the three study reports' own numbering (A 46, B 50,
C 45; overlaps between reports are counted per report, not hidden).
"Built" means encoded in the core, gate or this proof standard — it
does **not** mean wired into every app or proven on a device; the
per-app slices below are queued and device feel is UNVERIFIED.

- **Built: 136.** A 1–9, 11–36, 38, 39, 41–46 (43) · B 1–9, 11–50
  (49) · C 1–44 (44).
- **Queued: 5.** A10 caption-sync onboarding (needs real content) ·
  A37 per-app list hierarchy by weight (visual slices) · A40 task
  card ask + outcome in one card (KevoRoom slice) · B10 threshold
  haptics/detent (device) · C45 "visible in one viewing" taste call
  (the user's real-device judgement).
- **Rejected lessons: 0; rejected routes: 31**, named with reasons
  in `motion_ui.REJECTED` — timer checkmarks, fake sequencing,
  artificial latency, shrinking the sole control, colour-only state,
  silent clipping, blur-to-sharp, unbounded or repeated stagger,
  blank frames, swipe-only actions, optimistic toggles, overshoot on
  serious controls, undecoded heroes, blocking navigation, shared
  elements everywhere, un-scrimmed photo text, View-Transitions as a
  dependency, destructive-by-default completion, remote changes
  under the eye, layout-property animation, beat-on-bulk, 3D tilt,
  casino numbers, in-app toggle over the OS, exits on error/shutdown,
  bounce presets, text morphing, a motion library, and copying the
  look or copy.

## Allocation — queued gated slices

Shared core once; each app ships only its slice, each with gate proof
(A/B same fixture, action twice, reduced on, post-state counts,
desktop + mobile) and the user's device verdict before Done.

- **AnF** (8 GB companion): exit fades and the low-power/reduced path
  first; AsyncButton for send/repair/self-test (morph only for real
  long verified ops); make-room for reminders with remote changes
  behind a pill; rolling only for settled wins, never tokens, clock
  or streaming; wake/alarm instant and plain, zeta at least 1, never
  delayed by motion; proof under real generation load — a transition
  that stutters then fails, however it looks idle. Caption-sync
  first-run readiness when content is real.
- **AnFBooks**: the carry pilot — cover to detail to reader header,
  placeholder identity when no art, missing/deleted/deep-link
  fallbacks, bitmap budget, proven on the real phone before it
  spreads; AsyncButton for voice-model download and import (result
  line under the button); rolling for pages/minutes on finishing a
  session, never live playback; player and picker exits; the reading
  surface itself stays still.
- **AnFSpanish**: rolling XP, cards reviewed, story progress (effort
  celebrated, loss never dramatised); word-known make-room with undo
  and count in-beat, no beat penalty in fast review; story cover
  carry after the Books pilot; card flips become crossfades under
  reduced motion; nothing staggered or rolled in the answer loop —
  grading latency is learning latency.
- **KevoRoom**: least motion on purpose — a work surface whose data
  is other agents' claims. Queue make-room with verified-only checks
  and remote changes behind the pill (when it is safe to auto-apply
  is a design decision in that slice), modal/panel exits,
  destructive confirms for room/member/token actions, task card ask
  + outcome (A40), rolling queue counts on refresh only. No carry.
- **Platform**: native equivalents and OS reduced-motion detection
  where a webview does not report it; row-collapse height animation
  only with its own perf proof; haptics pairing as a device taste
  call. Sound: none proposed.

## Proof and limits

29 unit tests (state machines, refusals, the demos' measured failures
failing our gate, JS/CSS token drift, wiring). `node --check` clean;
the JS pure spec exercised in node. Desktop + mobile screenshots of a
labelled replica using the real `motion.css`/`motion.js` (verified
success, busy, unverified refused, correct count with updates pill,
settled roll, plain streak loss, destructive confirm) — a replica,
not a device, and a still cannot prove feel.

UNVERIFIED: real-device feel and frame timing (8 GB laptop under
load, phone), overshoot was implied by the demos' numbers not seen,
easing inferred from frame samples, webview reduced-motion reporting,
haptics, carry pilot, and every per-app slice. Scripted-success demos
showed no failure behaviour; all of ours is designed, then tested,
not observed.
