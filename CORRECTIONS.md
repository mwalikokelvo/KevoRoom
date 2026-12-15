# Corrections-mining local loop

Shared core `kevoroom/corrections.py` (KevoRoom + AnF slice reuse).
Local heuristics only: no network, no file writes, no model call.
Mined quotes are private/local, secret-redacted, never bundled or
committed with real history; every install starts empty.

- `flag_chats`: user corrections only (too verbose, wrong, made
  repeat, ignored instruction, asked needlessly).
- `mine`: pattern counts only in 3+ distinct chats; below threshold
  suppressed; counts + evidence quotes returned to the caller.
- `compile_instructions`: draft strictly under 1500 chars, each line
  traced to its count, `approved=False` always.
- `approve_draft`: explicit user approval is the only path to apply.
- `pre_answer_checklist`: silent deterministic check from approved
  patterns only; drafts ignored; `model_calls: 0`.

Rejected: sending private history to a cloud classifier by default.
UNVERIFIED: live history mining on device, AnF reply-path wiring.
