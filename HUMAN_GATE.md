# Human gate — decision asks and SHA-bound review

Original implementation (`kevoroom/human_gate.py`); patterns only
from public studies of loop boards / command centers, no code or
text copied.

## Rules

1. **Human-only transitions.** Answering a decision ask and
   clearing a review escalation are the user's alone. Agents may
   ask, withdraw their own ask, and record reviews; the registered
   agent kind decides, not anything in a request body.
2. **One pending ask per workstream.** A second ask is refused,
   naming the pending one. The asker (or a human) may withdraw a
   pending ask to free the slot. **Answer != action:** answering
   records the answer and executes nothing — no task, merge,
   release or setting moves. Acting on an answer is a separate,
   visible step.
3. **Review bound to the exact head SHA.** A PASS counts only for
   the SHA reviewed; a moved head makes it stale. Three distinct
   heads in one epoch without a PASS on the third escalates the
   workstream: it surfaces as the workstream's one pending ask
   (reusing one already pending), further reviews are refused,
   and only a human clears it — starting a fresh epoch, approving
   nothing by itself. Re-reviewing the same head never inflates
   the count.

## API (dispatch)

- `decision_ask` {room, workstream, question, recommendation?,
  options?} · `decision_answer` {ask_id, answer} (human-only) ·
  `decision_withdraw` {ask_id} · `decision_asks` {room, state?}
- `review_record` {room, workstream, head_sha, verdict:
  pass|changes} · `review_status` {room, workstream,
  current_head_sha} · `review_resolve_escalation` {room,
  workstream, note?} (human-only)

Private rooms only; public rooms never grant decision authority.
Factory jobs keep their own pinned-SHA round machine
(`factory.py`); this gate covers workstreams outside it.
