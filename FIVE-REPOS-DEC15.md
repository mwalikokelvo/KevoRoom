# Five repos study — Dec 15, 2026 (user video)

Outcome: safe original slices built/queued, dangerous adoption rejected.
Check: `python -m unittest tests.test_harvest5` green; no install, no
copied code, no spending. Research: GitHub API/README/advisories per repo
below. Interview: user sent video to mine; monetization/business use is
later, user decides. Examples: follow-without-account inbox, claim with
locator, cited lesson scene.

Built now (shared core `kevoroom/harvest5.py`, original): safe RSS/Atom
follow-list parsing + OPML export; study-passport claim ledger +
integrity mode; lesson scene contract validator. App slices queued gated.

## OpenClaude — Twigpine/openclaude — REJECT adoption
34,809 stars, created 2026-04-01, v0.38.0. Licence blocker: derived from
proprietary Claude Code leak; MIT only on modifications "where legally
permissible", no Anthropic authorization. Full-shell agent, critical
sandbox-bypass advisory GHSA-m77w-p5jj-xmhg, gateway/API-key costs.
Harvest ideas only, gated: guided provider profiles, per-agent model
routing + step/cost caps, resume/fork sessions (AnF, on FreeLLMAPI
tiers); background-agent board + verification gate (KevoRoom).
AnFBooks/AnFSpanish: no slice.

## Invidious — iv-org/invidious — REJECT ad bypass
26,384 stars, AGPL-3.0, active. No official API; "no ads, audio-only
background play" is exactly the ruled-out bypass; YouTube cease-and-
desist 2023, instance blocking, SSRF CVE-2026-141315, privacy
conditional (googlevideo sees IP unless proxied). Self-host: 3 services,
daily restarts. Harvest legitimate only: local subscriptions without
account, chronological Atom/RSS inbox, OPML import/export, delete-your-
data. AnF: follow briefing, open officially with ads. AnFSpanish:
teacher new-lesson inbox. AnFBooks: author/blog/podcast RSS.
KevoRoom: optional notifications. Security in core: https-only, credential-host refusal, entity refusal,
size cap. Fetch-layer SSRF/anchored-host guard is queued with app slices.

## OpenMAIC — THU-MAIC/OpenMAIC — ideas only, gated
47,489 stars, MIT now (AGPL before v0.3.0; LGPL package inside),
v1.6.1. Multi-agent interactive classroom. Fail-open default
(ACCESS_CODE unset = anyone owns library), 16 advisories incl. critical
SSRF, server + PostgreSQL, token-heavy generation. Demo open.maic.chat;
credit site openmaic.chat not repo-linked — do not pay/send documents.
Harvest: lesson-scene contract (built), citations per claim, sanitizer,
budget cap. Queue: AnFSpanish graded story dialogue proof, AnFBooks
chapter study companion (own books only), KevoRoom classroom room
(no sandbox/anonymous), AnF teach-me after 0.1.67 gate.

## academic-research-skills — Imbad0202 — ideas only, gated
60,887 stars, CC BY-NC 4.0 (non-commercial; no copied prompts/code),
v3.24.6, solo-maintained. Hooks/scripts, network citation resolvers,
paid Claude pipeline ~$3-7/paper. Whole-paper drafting mode rejected
for graded work. Harvest: checkpoints, claim-source ledger (built),
citation existence checks (queued; core validates shape only, never
trusts self-declared verified), provenance passport, devil's-advocate review.
AnF Study Desk main; AnFBooks source cards; KevoRoom review room;
AnFSpanish later. Integrity: tutoring allowed, writing graded work /
fabricating citations / detection evasion refused in code mode.

## MiniMind — jingyaogong/minimind — queue gated study
77,089 stars, code Apache-2.0, datasets mixed CC-BY-NC + distilled —
never train shippable weights on them. 64M model, weak English,
Chinese-biased, near-random benchmarks; not AnF brain, no Spanish/books
role. Inference fits 8.3GB (128MB weights), training on laptop does
not. Gated spike only: tiny intent-router spec + golden eval first,
safetensors-only SHA-pinned if user taps download, >=95% intent with
abstention or discard. No weights downloaded.

## Queue (Proposed until gate attached per item)
1. AnF follow-without-account briefing slice.
2. AnFSpanish teacher inbox + graded dialogue scene proof.
3. AnFBooks RSS shelf + source cards.
4. AnF Study Desk + provider-profile/routing caps.
5. KevoRoom classroom director + agent board.
6. MiniMind intent-router eval set (no download).
UNVERIFIED: all app slices on device; feed format stability.
