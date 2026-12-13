# Teach-back mode

Kelvin video Dec 13, 2026: the fluency illusion — AI practice tests
feel familiar, but recognition is not production.

Outcome: the user teaches, the app is the student. "Ask me to teach
this material to you. If vague/incomplete/wrong, keep asking until I
explain clearly." Gaps list at the end, honest confidence, never do
the user's homework.

Check: `python -m unittest tests.test_teachback` — vague/short keeps
asking, clear explanation finishes with gaps listed, homework request
refused and redirected, Spanish mode requires Spanish.

Research: video above; existing study surfaces audited — no teach-back
in AnF/AnFBooks/AnFSpanish/KevoRoom before this. Deterministic local
engine (`kevoroom/teachback.py`), no model, no upload: paste notes /
slides / chapter text, key concepts extracted, explanation scored by
unaided coverage. Confidence = share of key ideas produced, labelled
as such — not a grade, not proof of correctness (a local model can
deepen wrongness checks later in AnF; UNVERIFIED until then).

Interview: clear from Kelvin's brief; no questions blocking v1.
Examples: photosynthesis fixture in tests; Spanish prompt
"Enséñame este material en español…".

Allocation (shared core once, each app its slice):
- KevoRoom: built here — engine + `teachback_start`/`teachback_check`
  API + Teach-back UI section (More group), screenshot proof.
- AnF: QUEUED study-companion slice — upload notes/slides/readings
  local, teach-back session; post-0.1.67, never blocks the gate.
- AnFBooks: QUEUED after-chapter teach-back on chapter text.
- AnFSpanish: QUEUED explain-in-Spanish slice on story/lesson text.
Each slice: Prompt Pyramid gate, screenshot proof, Kelvin ears/eyes.
