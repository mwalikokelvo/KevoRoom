# AGENTS.md — Kevo Room

Private partner-coordination room. User decides · Dot owns queue ·
Codex builds · Kevo reviews/merges (green, independent review, one at
a time) · Grok bots keep lanes · Claude advises/builds when invited.
Main locked: branch + PR. Ponytail: smallest change that fully
solves it. Ad-free, no premium upsell, never commit secrets, no
spending, private/sideloaded only unless the user decides otherwise.

## Prompt Pyramid forever gate (User, Dec 13, 2026)
Everything passes through this before building — every task, study,
build and PR. See PROMPTING.md; enforced by `kevoroom/prompting.py`.

1. Outcome: the finished thing, not steps.
2. Check: a pass/fail check you can run.
3. Research: read repo/docs/source first; cite what you read.
4. Interview: when unclear, ask the user plain questions one at a
   time, write the spec (Version 1 vs Later), then build.
5. Examples: 1–3 real examples of good output / taste.

No massive prompts, IMPORTANT/ALL CAPS pressure, "think hard" or
"keep going, don't be lazy" as substitutes. Ungated tasks are intake
only (`Proposed`): interview, `attach_prompt_gate`, then claim.
Registry `queued`/`built` need the gate; `learned` is intake.
Every PR fills the Prompt Pyramid checklist in the PR template.

## Working rules
- Naming: never write the user's personal name in code, docs, seed
  data, tests, commit messages or PR text. Use `user`/`User` for the
  person (possessive: the user's), `owner` for the owner role/fixture,
  and `Always&Forever` for the brand/full-name form. Identifiers too:
  the waiting-on-the-user status/action/API keys were renamed to the
  `user` form on Dec 17, 2026 with shape-based DB migration and input
  aliases (nothing breaks; the old strings are never written again).
  Signing/package names and the owner username in repo URLs/API paths
  and `Kevo` stay as-is.
- Tests: `python -m unittest discover -s tests -v`
  (CI installs `requirements-e2ee.txt` first; core is stdlib-only).
- Evidence or UNVERIFIED on completion; never verify your own work.
- CLAIM = PROOF (user, Dec 22, 2026): no 'built/queued/merged/released/done' claim without checking the canonical source (this repo / canonical spine / filesystem) in the same breath. Never declare work missing from one unchecked location. One canonical folder per system; diverged duplicates are detected and unified, never written to in parallel. The user never follows up agent claims; agents audit their own and report false ones plainly.
- Public rooms never grant decision/merge/release/spending authority.
- Every install starts empty; no secrets or personal memory bundled.
- Harvest after every study/PR: `harvest_check` per-app verdict or
  reject with evidence; shared core once, each app only its slice.
- Corrections become rules once (`add_rule`), applied everywhere.
