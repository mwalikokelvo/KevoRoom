# Daily mental workout — harvest (Dec 16, 2026)

Outcome: a daily 30-minute mental workout the user can actually keep —
one question, handwriting, reading, gradual difficulty, a media diet,
and rest planned in. Check: `tests/test_mental_workout.py` green in CI;
device/UI wiring UNVERIFIED until each app ships its slice.
Research: the video the user sent (writing + reading as the workout,
make it harder gradually, flow, have fun, novelty, heroic small steps).
Examples: the video's own framing; prompts here are original wording,
nothing copied, no medical or intelligence claims.

## Littlest lessons
- One question beats ten tabs: depth is the workout.
- Handwriting slows thought down on purpose; paper is a feature.
- Progressive overload, gently: level rises every 7 sessions, capped.
- Flow needs guardrails: phone away, one tab, visible timer.
- Nutrition/craftsman/rest are supports, not scores: the planner gives
  no nutrition advice and treats rest as part of the program.
- A North Star sentence at the top keeps the session pointed somewhere.
- Media diet is a budget the user sets, traded for reading, not shame.
- Sleep guard: late hour, six-day run, or a short logged night suggests
  rest instead of pushing through.

## Allocation (shared core once, each app its slice)
- KevoRoom: this shared core (`kevoroom/mental_workout.py`) + catalogue.
- AnF: daily prompt in the morning brief, session timer, rest guard
  before late-night nudges. Queued.
- AnFBooks: reading block from the current book, handwriting prompt
  after a chapter, streak beside reading time. Queued.
- AnFSpanish: Spanish prompt variant (`lang="es"`), same timer/streak.
  Queued.
- Reject: health/intelligence promises, copied prompt text, streak
  punishment, nutrition prescriptions, paid tiers.
