# Skill-folder architect (harvest, Dec 16 2026)

Video claim: "agents are a waste of time" — stop building a new agent
per domain; build skills instead. Verified against sources, not the
headline: Anthropic's Barry Zhang / Mahesh Murag define Agent Skills as
organized folders packaging composable procedural knowledge, loaded by
progressive disclosure (metadata first, SKILL.md on match, resources on
demand); `anthropics/skills` is the public repo (no repo-wide licence
declared via API — treat contents per-file, copy nothing). RinDig/
icm-architect verified MIT, an agent skill that designs a process into
a folder-structure workspace or restructures an existing folder. Ideas
only; no code or text copied from either.

## What we already have vs the gap

- Have: guard pilot (25 rules, shadow->warn->block, CI mirror),
  CONTEXT.md hierarchy (root narrows per tree), Prompt Pyramid gate,
  capability registry, .learn promotion gate.
- Gap: no validator for skill folders themselves, no metadata/body
  budget, no duplicate/risk scan, no prune plan. AnF carries ~968
  SKILL.md files (~230 MB trees, many exact duplicates, per Dec 15
  audit) — the opposite of progressive disclosure.

## Built here (original, stdlib, pure functions)

`kevoroom/skill_architect.py`: frontmatter parse, validation (name,
description routing, metadata/body budgets), script risk markers
(network/subprocess/secret/destructive/wildcard — flagged, never
executed), exact-duplicate detection, caps (30 skills, 500 KB total),
reviewable prune tiers (keep / fix / merge-duplicate /
archive-candidate; pinned skills always keep; nothing deletes), and an
original scaffold generator. Tests in `tests/test_skill_architect.py`.

## AnF prune plan (queued, gated, batches)

1. Audit: run validator over AnF skill trees; publish counts,
   duplicates, risk flags, metadata cost. No deletions.
2. Dedup: exact duplicates -> one canonical copy + index/lockfile so
   restore is always possible.
3. Tier: keep (used, valid) / fix (budget, description) /
   archive-candidate (broken, unused), user pins first.
4. Delete only in reviewed batches, green CI each, cap <=30 skills
   and <500 KB enforced by guard rule after promotion ladder.
5. Roll the same validator to AnFBooks/AnFSpanish skill folders;
   shared core here, each app ships only its slice.

Allocation: KevoRoom catalogue + validator; AnF primary consumer
(prune), AnFBooks/AnFSpanish later slices. Device/live UNVERIFIED.
