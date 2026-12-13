# Prompt Pyramid — how we prompt partners

Source: Kelvin video Dec 12, 2026 (Prompt Pyramid) + Anthropic Claude
Code best practices (docs.claude.com, checked Dec 12, 2026). Video
claims UNVERIFIED beyond the frames shown; Anthropic points below
are from their published guidance summaries.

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
4. **Real examples / taste.** Show 2–3 real examples of good output;
   examples steer format/tone/structure more reliably than adjectives.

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
- Shared/KevoRoom: this recipe in prompt/recipe library; interview-
  to-build-plan in Ask onboarding; registry rule below.
- AnF: finished-thing + check for companion tasks; taste examples
  for voice/persona; short AGENTS.md, no architecture dumps.
- AnFBooks: reading/voice taste examples (Kelvin ears = check);
  research-first before read-aloud changes.
- AnFSpanish: lesson taste examples from credible sources; interview
  Kelvin on dialect/level before content rounds.
