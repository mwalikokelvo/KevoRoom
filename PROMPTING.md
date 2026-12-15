# Prompt Pyramid — forever gate

User, Dec 13, 2026: **everything passes through this forever** —
every task, study, build and PR checks outcome + pass/fail,
research-first evidence, interview when unclear, and real
examples/taste before building. No massive prompts, IMPORTANT/ALL
CAPS pressure, "think hard" or "keep going, don't be lazy" as
substitutes. Source: User video Dec 12, 2026 (Prompt Pyramid) +
Anthropic Claude Code best practices (docs.claude.com, checked
Dec 12, 2026). Video claims UNVERIFIED beyond the frames shown.

## The pyramid (in order)
1. **Finished thing, not steps.** State the outcome and what done
   looks like; let the partner choose steps. Give a pass/fail check
   it can run (tests, build, health) — Anthropic's central advice.
2. **Research first.** Before building, read the repo/docs/source.
   Tell the partner what it cannot see in the code: file, symptom,
   what fixed looks like, examples, screenshots.
3. **Interview me.** For ambiguous work, partner asks plain questions
   one at a time, then writes the spec (Version 1 vs Later) before
   building. Anthropic: brainstorm/interview first, then spec.
4. **Real examples / taste.** Show 1–3 real examples of good output;
   examples steer format/tone/structure more reliably than adjectives.

## The gate spec (required before building)
```json
{
  "outcome": "the finished thing, what done looks like",
  "check": "pass/fail check the partner can run",
  "research": ["repo/docs/source read first, with paths or links"],
  "interview": {"status": "clear", "note": "why it is clear"},
  "examples": ["1-3 real examples of good output / taste"]
}
```
Unclear work: `"unclear": true` plus
`"interview": {"status": "answered", "questions": [...],
"answers": [...]}`. `{"status": "needed"}` never passes — interview
User first, write the spec, then resubmit. Placeholders
(tbd/todo/none), unknown fields, specs over 4000 chars, 13+ numbered
steps, IMPORTANT, 3+ ALL-CAPS words, and pressure phrases are
rejected by `kevoroom/prompting.py`. The validator checks shape, not
truth: research claims still need evidence + independent review,
UNVERIFIED where unproven.

## Where it is enforced
- **Tasks** (`core.create_task`): with a valid `gate` a task queues;
  without one it is intake only (`Proposed`, `prompt_gate: missing`,
  interview checklist returned) and cannot be claimed or assigned.
  `attach_prompt_gate` completes the interview and queues it.
  Pressure/massive titles are rejected outright. Automation recipes
  and routines pass a provenance gate (User-approved recipe/routine
  is the interview; trigger state is the research). GitHub-imported
  tasks arrive ungated and need `attach_prompt_gate` before claim.
- **Ask** (`work.ask_command`): `queue <task>` and
  `assign <task> to <partner>` return `needs_gate` + interview
  questions and change nothing until a valid `gate` is supplied
  (confirm-first still applies).
- **Registry/harvest** (`registry.py`): `learned` is intake;
  `queued`/`built` require a validated gate (stored on the entry).
  Harvest batches pre-validate the gate atomically — one ungated
  queued/built candidate rejects the whole batch. `proven`/`failed`/
  `rejected` keep the evidence rule.
- **Marketplace**: skill instructions and bot-role prompts reject
  massive/pressure text.
- **PRs**: `.github/pull_request_template.md` carries the checklist;
  `AGENTS.md` carries the standing rule for every partner.

## Stop doing
- Massive detailed step-by-step prompts (they freeze wrong plans).
- IMPORTANT / ALL CAPS emphasis. Anthropic: if a line keeps being
  missed, emphasis won't fix it — move must-never-bend rules to
  hooks/deny rules/gates, not louder text.
- "Think hard", "keep going, don't be lazy" — set effort/checks
  instead; a runnable check keeps work going honestly.
- Architecture dumps in every prompt. Architecture that must persist
  goes in a short CLAUDE.md/AGENTS.md: under ~200 lines, only what
  the partner cannot work out from code, exact test/lint commands,
  misleading places, decisions not in repo, corrections made twice.
  Procedures go in skills/recipes; folder rules scoped by path.

## Harvest allocation (smart, all apps)
- Shared/KevoRoom: this gate in `kevoroom/prompting.py`; Ask
  queue/assign interview path; registry rule above.
- AnF: finished-thing + check for companion tasks; taste examples
  for voice/persona; short AGENTS.md, no architecture dumps.
- AnFBooks: reading/voice taste examples (User ears = check);
  research-first before read-aloud changes.
- AnFSpanish: lesson taste examples from credible sources; interview
  User on dialect/level before content rounds.

## Prompt compiler (Master Prompt video, Dec 15 2026)
Structure mined, claims UNVERIFIED: 4D deconstruct / diagnose /
develop / deliver; auto complexity (simple -> BASIC, complex or
professional -> DETAIL, override either way); platform adapters
for ChatGPT (markdown), Claude (XML tags), Gemini and other
(plain sections); DETAIL asks clarifying questions for missing
outcome / pass-fail check / research / example and delivers
nothing until answered (interview first); BASIC fills plain
defaults labelled as assumptions. Delivered spec is concise
(<=1500 chars), outcome + validation scenario + research +
example, pressure/massive input rejected by the same validator.
Memory note: do not save optimization sessions to memory —
`compile_prompt` returns `save_to_memory: false` and stores
nothing. Tool: `compile_prompt` in `kevoroom/prompting.py`,
exposed via dispatch. Validation scenarios are distinct from
context (10x AI-native prompting video, same day): the check
field names scenarios to prove, not implementation steps.
